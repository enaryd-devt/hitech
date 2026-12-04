from odoo import api, fields, models


class BiometricFingerprint(models.Model):
    """Fingerprint template of an employee, read on the device where he was
    enrolled and written on the other devices of his work zones."""
    _name = 'biometric.fingerprint'
    _description = 'Empreinte digitale'
    _order = 'employee_id, finger_index'

    employee_id = fields.Many2one('hr.employee', string='Employé', required=True,
                                  ondelete='cascade', index=True)
    finger_index = fields.Integer(string='Doigt', required=True,
                                  help="Numéro du doigt sur la pointeuse (0 à 9).")
    valid = fields.Integer(default=1)
    template = fields.Text(string='Modèle', required=True,
                           help="Modèle d'empreinte de la pointeuse (hexadécimal).")
    size = fields.Integer(string='Taille (octets)', compute='_compute_size', store=True)
    source_device_id = fields.Many2one('biometric.device.details', string='Lue sur',
                                       ondelete='set null')
    captured_at = fields.Datetime(string='Lue le', default=fields.Datetime.now)

    _sql_constraints = [
        ('employee_finger_unique', 'unique(employee_id, finger_index)',
         "Un seul modèle par doigt et par employé."),
    ]

    @api.depends('template')
    def _compute_size(self):
        for record in self:
            record.size = len(record.template or '') // 2

    @api.depends('employee_id', 'finger_index')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s - doigt %s' % (record.employee_id.name or '', record.finger_index)

    def _relay_payload(self):
        return [{'fid': record.finger_index, 'valid': record.valid or 1, 'template': record.template}
                for record in self]

    def _zk_fingers(self, uid):
        from zk.finger import Finger
        return [Finger(uid, record.finger_index, record.valid or 1, bytes.fromhex(record.template))
                for record in self]
