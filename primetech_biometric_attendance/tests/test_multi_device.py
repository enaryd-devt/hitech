# -*- coding: utf-8 -*-
import json
from datetime import datetime
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from .test_biometric_device import FakeConnection, FakePunch, FakeUser


class FakeTemplate:
    def __init__(self, uid, fid, template, valid=1):
        self.uid, self.fid, self.template, self.valid = uid, fid, template, valid


class FakeMultiConnection(FakeConnection):
    """Device keeping users and fingerprint templates in memory."""

    def __init__(self, users=None, templates=None, attendance=None, next_uid=50):
        super().__init__(users=users, attendance=attendance)
        self.templates = templates or []
        self.next_uid = next_uid
        self.saved_templates = []

    def get_templates(self):
        return self.templates

    def set_user(self, uid=None, name='', privilege=0, password='', group_id='', user_id='', card=0):
        existing = next((user for user in self.users_list if str(user.user_id) == str(user_id)), None)
        if existing:
            existing.name, existing.privilege, existing.card = name, privilege, card
            return
        self.users_list.append(FakeUser(str(user_id), name, uid=uid or self.next_uid, privilege=privilege, card=card))
        self.next_uid += 1

    def save_user_template(self, user, fingers=()):
        self.saved_templates.append((user.uid, [(finger.uid, finger.fid, finger.template) for finger in fingers]))


@tagged('post_install', '-at_install')
class TestMultiDevice(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = False
        Device = cls.env['biometric.device.details']
        cls.office = Device.create({'name': 'Bureau', 'device_ip': '10.0.0.1', 'port_number': 4370,
                                    'timezone': 'Africa/Douala'})
        cls.warehouse = Device.create({'name': 'Magasin', 'device_ip': '10.0.0.2', 'port_number': 4370,
                                       'timezone': 'Africa/Douala'})
        cls.employee = cls.env['hr.employee'].create({'name': 'Agent mobile', 'device_id_num': '10'})
        cls.account = cls.env['biometric.device.user'].create({
            'device_id': cls.office.id, 'device_user_id': '10', 'employee_id': cls.employee.id,
            'device_user_name': 'AGENT MOBILE', 'card': '123456', 'privilege': '0'})
        cls.template = bytes.fromhex('4f4b' * 20)
        cls.connections = {
            cls.office.id: FakeMultiConnection(users=[FakeUser('10', 'AGENT MOBILE', uid=3)],
                                               templates=[FakeTemplate(3, 6, cls.template)]),
            cls.warehouse.id: FakeMultiConnection(next_uid=70),
        }

    def devices(self):
        connections = self.connections
        return patch.object(type(self.office), '_connect_device', autospec=True,
                            side_effect=lambda device: connections[device.id])

    def test_register_on_second_device_copies_account_and_fingerprints(self):
        wizard = self.env['biometric.employee.device.wizard'].with_context(
            default_employee_ids=self.employee.ids).create({'device_ids': [(6, 0, self.warehouse.ids)]})
        with self.devices():
            wizard.action_apply()
        fingerprint = self.employee.biometric_fingerprint_ids
        self.assertEqual(len(fingerprint), 1)
        self.assertEqual((fingerprint.finger_index, fingerprint.template), (6, self.template.hex()))
        self.assertEqual(fingerprint.source_device_id, self.office)
        account = self.env['biometric.device.user'].search([('device_id', '=', self.warehouse.id)])
        self.assertEqual((account.device_user_id, account.employee_id, account.card, account.device_user_name),
                         ('10', self.employee, '123456', 'AGENT MOBILE'))
        warehouse = self.connections[self.warehouse.id]
        self.assertEqual([user.user_id for user in warehouse.users_list], ['10'])
        # Written with the UID of the warehouse device, not the one of the office.
        self.assertIn((70, [(70, 6, self.template)]), warehouse.saved_templates)
        self.assertEqual(self.employee.biometric_device_count, 2)

        # A punch on the warehouse device belongs to the same employee.
        warehouse.attendance = [FakePunch('10', datetime(2026, 11, 24, 8, 0))]
        with self.devices():
            self.warehouse._run_synchronization()
        punch = self.env['zk.machine.attendance'].search([('device_id', '=', self.warehouse.id)])
        self.assertEqual(punch.employee_id, self.employee)

    def test_relay_device_receives_fingerprints_with_the_user(self):
        relay = self.env['biometric.device.details'].create({
            'name': 'Chantier', 'device_ip': '192.168.1.201', 'port_number': 4370,
            'timezone': 'Africa/Douala', 'connection_mode': 'relay'})
        self.env['biometric.fingerprint'].create({
            'employee_id': self.employee.id, 'finger_index': 1, 'template': self.template.hex()})
        wizard = self.env['biometric.employee.device.wizard'].create({
            'employee_ids': [(6, 0, self.employee.ids)], 'device_ids': [(6, 0, relay.ids)]})
        wizard.action_apply()
        queue = json.loads(relay.relay_user_queue)
        push = next(item for item in queue if item['name'] == 'push_user')
        self.assertEqual(push['user_id'], '10')
        self.assertEqual(push['fingers'], [{'fid': 1, 'valid': 1, 'template': self.template.hex()}])

    def test_fingerprints_from_gateway_are_stored_and_propagated(self):
        relay = self.env['biometric.device.details'].create({
            'name': 'Chantier', 'device_ip': '192.168.1.201', 'port_number': 4370,
            'timezone': 'Africa/Douala', 'connection_mode': 'relay'})
        self.env['biometric.device.user'].create({
            'device_id': relay.id, 'device_user_id': '10', 'employee_id': self.employee.id})
        self.env['biometric.device.user'].create({
            'device_id': self.warehouse.id, 'device_user_id': '10', 'employee_id': self.employee.id})
        relay._queue_relay_pull_fingers(['10'])
        relay._queue_relay_pull_fingers()  # a request for all users replaces the narrower one
        pulls = [item for item in json.loads(relay.relay_user_queue) if item['name'] == 'pull_fingers']
        self.assertEqual(pulls, [{'name': 'pull_fingers', 'ref': 'fingers', 'user_ids': []}])
        with self.devices():
            relay._apply_relay_fingers_result({'command': 'pull_fingers', 'ok': True, 'fingers': [
                {'user_id': '10', 'fid': 2, 'valid': 1, 'template': self.template.hex()}]})
        self.assertEqual(self.employee.biometric_fingerprint_ids.finger_index, 2)
        warehouse = self.connections[self.warehouse.id]
        self.assertEqual(warehouse.saved_templates[-1][1], [(70, 2, self.template)])

    def test_identifier_used_by_another_employee_is_refused(self):
        other = self.env['hr.employee'].create({'name': 'Autre'})
        self.env['biometric.device.user'].create({
            'device_id': self.warehouse.id, 'device_user_id': '10', 'employee_id': other.id})
        wizard = self.env['biometric.employee.device.wizard'].create({
            'employee_ids': [(6, 0, self.employee.ids)], 'device_ids': [(6, 0, self.warehouse.ids)],
            'copy_fingerprints': False})
        with self.devices():
            result = wizard.action_apply()
        self.assertEqual(result['params']['type'], 'warning')
        self.assertIn('déjà utilisé', result['params']['message'])
        account = self.env['biometric.device.user'].search([('device_id', '=', self.warehouse.id)])
        self.assertEqual(account.employee_id, other)
