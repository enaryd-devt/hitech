import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class BiometricEmployeeDeviceWizard(models.TransientModel):
    """Register employees on several devices so that they can punch on the
    device of their work zone of the day (same identifier, name, card,
    password and fingerprints everywhere)."""
    _name = 'biometric.employee.device.wizard'
    _description = 'Enregistrer des employés sur plusieurs pointeuses'

    employee_ids = fields.Many2many('hr.employee', string='Employés', required=True)
    device_ids = fields.Many2many(
        'biometric.device.details', string='Pointeuses', required=True,
        help="Pointeuses sur lesquelles les employés doivent pouvoir pointer.")
    copy_fingerprints = fields.Boolean(
        string='Recopier les empreintes', default=True,
        help="Lit les empreintes sur la pointeuse où l'employé a été enrôlé et les envoie "
             "aux autres pointeuses. Les visages ne peuvent pas être recopiés : ils doivent "
             "être enrôlés sur chaque pointeuse.")
    summary = fields.Html(compute='_compute_summary')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        context = self.env.context
        ids = context.get('default_employee_ids') or (
            context.get('active_ids') if context.get('active_model') == 'hr.employee' else [])
        if ids and 'employee_ids' in fields_list:
            values['employee_ids'] = [(6, 0, ids)]
        if ids and 'device_ids' in fields_list:
            employees = self.env['hr.employee'].browse(ids).sudo()
            values['device_ids'] = [(6, 0, employees.biometric_device_user_ids.filtered('active').device_id.ids)]
        return values

    @api.depends('employee_ids', 'device_ids')
    def _compute_summary(self):
        for wizard in self:
            rows = []
            for employee in wizard.employee_ids:
                accounts = employee.sudo().biometric_device_user_ids.filtered('active')
                rows.append('<li><b>%s</b> : identifiant %s, %s empreinte(s) dans Odoo, déjà sur %s</li>' % (
                    employee.name, employee.device_id_num or accounts[:1].device_user_id or '<i>aucun</i>',
                    len(employee.sudo().biometric_fingerprint_ids),
                    ', '.join(accounts.device_id.mapped('name')) or 'aucune pointeuse'))
            wizard.summary = '<ul class="mb-0">%s</ul>' % ''.join(rows) if rows else False

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group('hr_attendance.group_hr_attendance_manager'):
            raise UserError(_('Réservé aux responsables des présences.'))
        DeviceUser = self.env['biometric.device.user'].sudo().with_context(active_test=False)
        done, queued, errors = [], [], []
        for employee in self.employee_ids:
            employee = employee.sudo()
            accounts = employee.biometric_device_user_ids.filtered('active')
            user_id = employee.device_id_num or accounts[:1].device_user_id
            if not user_id:
                errors.append(_("%s : renseignez son identifiant biométrique.", employee.name))
                continue
            source = accounts.filtered(lambda account: account.device_user_id == user_id)[:1] or accounts[:1]
            targets = DeviceUser
            for device in self.device_ids:
                mapping = DeviceUser.search([('device_id', '=', device.id), ('device_user_id', '=', user_id)], limit=1)
                if mapping.employee_id and mapping.employee_id != employee:
                    errors.append(_("%(device)s : l'identifiant %(id)s est déjà utilisé par %(other)s.",
                                    device=device.name, id=user_id, other=mapping.employee_id.name))
                    continue
                values = {
                    'employee_id': employee.id,
                    'active': True,
                    'device_user_name': source.device_user_name or (employee.name or '')[:24],
                    'privilege': source.privilege or '0',
                    'card': source.card or False,
                    'password': source.password or False,
                }
                if source.punch_method_ids:
                    values['punch_method_ids'] = [(6, 0, source.punch_method_ids.ids)]
                if mapping:
                    mapping.write(values)
                else:
                    mapping = DeviceUser.create(dict(values, device_id=device.id, device_user_id=user_id))
                targets |= mapping
            if self.copy_fingerprints and not employee.biometric_fingerprint_ids:
                # Read them where the employee is enrolled: they are then sent to
                # all his accounts (now for a direct connection, through the gateway
                # at its next synchronisation otherwise).
                for account in accounts.filtered(lambda account: account.device_id not in self.device_ids) or accounts:
                    try:
                        account.device_id._fetch_fingerprints([account.device_user_id])
                    except Exception as error:
                        errors.append(_("%(device)s : empreintes de %(employee)s non lues (%(error)s).",
                                        device=account.device_id.name, employee=employee.name, error=error))
            for mapping in targets:
                try:
                    mapping.device_id._push_device_user(mapping)
                except Exception as error:
                    errors.append(_("%(device)s : %(employee)s non envoyé (%(error)s).",
                                    device=mapping.device_id.name, employee=employee.name, error=error))
                    continue
                (queued if mapping.device_id.connection_mode == 'relay' else done).append(
                    '%s → %s' % (employee.name, mapping.device_id.name))
        lines = []
        if done:
            lines.append(_('Enregistré(s) : %s.', ', '.join(done)))
        if queued:
            lines.append(_("Transmis à la passerelle (prochaine synchronisation) : %s.", ', '.join(queued)))
        if errors:
            lines.append(_('À vérifier : %s', ' '.join(errors)))
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': _('Pointeuses multiples'),
            'message': ' '.join(lines) or _('Rien à faire.'),
            'type': 'warning' if errors else 'success',
            'sticky': bool(errors),
            'next': {'type': 'ir.actions.act_window_close'},
        }}
