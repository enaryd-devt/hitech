from odoo import _, api, fields, models, Command
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero


class PrimetechFundTransfer(models.Model):
    _name = "primetech.fund.transfer"
    _description = "Transfert de fonds entre journaux"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Numéro", required=True, copy=False, readonly=True, default="/", index="trigram")
    date = fields.Date(
        string="Date", required=True, default=fields.Date.context_today, tracking=True,
    )
    company_id = fields.Many2one(
        "res.company", string="Société", required=True, readonly=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related="company_id.currency_id", string="Devise")
    journal_from_id = fields.Many2one(
        "account.journal", string="Journal source", required=True, tracking=True, check_company=True,
        domain="[('type', 'in', ('bank', 'cash')), ('default_account_id', '!=', False)]",
    )
    journal_to_id = fields.Many2one(
        "account.journal", string="Journal destination", required=True, tracking=True, check_company=True,
        domain="[('type', 'in', ('bank', 'cash')), ('default_account_id', '!=', False), ('id', '!=', journal_from_id)]",
    )
    account_from_id = fields.Many2one(related="journal_from_id.default_account_id", string="Compte source")
    account_to_id = fields.Many2one(related="journal_to_id.default_account_id", string="Compte destination")
    amount = fields.Monetary(string="Montant", required=True, tracking=True, currency_field="currency_id")
    memo = fields.Char(string="Motif", tracking=True)
    reference = fields.Char(string="Référence externe", help="Numéro de bordereau, de transaction OM/MoMo, de chèque…")
    user_id = fields.Many2one("res.users", string="Initié par", default=lambda self: self.env.user, readonly=True)
    state = fields.Selection(
        [("draft", "Brouillon"), ("posted", "Validé"), ("cancel", "Annulé")],
        string="Statut", default="draft", required=True, readonly=True, copy=False, tracking=True,
    )
    move_id = fields.Many2one("account.move", string="Écriture comptable", readonly=True, copy=False)
    source_balance = fields.Monetary(
        string="Solde actuel source", compute="_compute_balances", currency_field="currency_id",
    )
    destination_balance = fields.Monetary(
        string="Solde actuel destination", compute="_compute_balances", currency_field="currency_id",
    )
    insufficient_funds = fields.Boolean(compute="_compute_balances")

    _sql_constraints = [
        ("amount_positive", "CHECK(amount > 0)", "Le montant du transfert doit être strictement positif."),
    ]

    # ------------------------------------------------------------------
    # Computes & constraints
    # ------------------------------------------------------------------

    @api.model
    def _get_journal_balance(self, journal, date=None):
        """Posted balance of the journal treasury account at ``date`` (today by default)."""
        if not journal.default_account_id:
            return 0.0
        date = date or fields.Date.context_today(self)
        groups = self.env["account.move.line"].sudo()._read_group(
            [("account_id", "=", journal.default_account_id.id), ("parent_state", "=", "posted"), ("date", "<=", date)],
            aggregates=["balance:sum"],
        )
        return (groups[0][0] or 0.0) if groups else 0.0

    @api.depends("journal_from_id", "journal_to_id", "amount", "state")
    def _compute_balances(self):
        for transfer in self:
            transfer.source_balance = self._get_journal_balance(transfer.journal_from_id)
            transfer.destination_balance = self._get_journal_balance(transfer.journal_to_id)
            transfer.insufficient_funds = (
                transfer.state == "draft"
                and transfer.journal_from_id.type == "cash"
                and float_compare(
                    transfer.amount,
                    self._get_journal_balance(transfer.journal_from_id, transfer.date),
                    precision_rounding=transfer.currency_id.rounding or 0.01,
                ) > 0
            )

    @api.constrains("journal_from_id", "journal_to_id")
    def _check_journals(self):
        for transfer in self:
            if transfer.journal_from_id == transfer.journal_to_id:
                raise ValidationError(_("Le journal source et le journal destination doivent être différents."))
            for journal in transfer.journal_from_id | transfer.journal_to_id:
                if journal.currency_id and journal.currency_id != transfer.company_id.currency_id:
                    raise ValidationError(_(
                        "Le journal %(journal)s est en %(currency)s : seuls les transferts en devise locale sont autorisés.",
                        journal=journal.display_name, currency=journal.currency_id.name,
                    ))

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("primetech.fund.transfer", sequence_date=vals.get("date")) or "/"
        return super().create(vals_list)

    def write(self, vals):
        locked = {"date", "journal_from_id", "journal_to_id", "amount"}
        if locked & set(vals) and self.filtered(lambda t: t.state == "posted"):
            raise UserError(_("Un transfert validé ne peut pas être modifié. Annulez-le d'abord."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_posted(self):
        if self.filtered(lambda t: t.state == "posted"):
            raise UserError(_("Impossible de supprimer un transfert validé. Annulez-le d'abord."))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _prepare_move_vals(self):
        self.ensure_one()
        label = _("Transfert %(name)s : %(from_journal)s → %(to_journal)s", name=self.name,
                  from_journal=self.journal_from_id.name, to_journal=self.journal_to_id.name)
        if self.memo:
            label = f"{label} — {self.memo}"
        return {
            "move_type": "entry",
            "journal_id": self.journal_from_id.id,
            "date": self.date,
            "ref": " / ".join(filter(None, [self.name, self.reference])),
            "company_id": self.company_id.id,
            "line_ids": [
                Command.create({
                    "name": label,
                    "account_id": self.journal_to_id.default_account_id.id,
                    "debit": self.amount,
                    "credit": 0.0,
                }),
                Command.create({
                    "name": label,
                    "account_id": self.journal_from_id.default_account_id.id,
                    "debit": 0.0,
                    "credit": self.amount,
                }),
            ],
        }

    def action_post(self):
        for transfer in self:
            if transfer.state != "draft":
                raise UserError(_("Seul un transfert en brouillon peut être validé."))
            if float_is_zero(transfer.amount, precision_rounding=transfer.currency_id.rounding) or transfer.amount < 0:
                raise UserError(_("Le montant du transfert doit être strictement positif."))
            for journal in transfer.journal_from_id | transfer.journal_to_id:
                if not journal.default_account_id:
                    raise UserError(_("Le journal %s n'a pas de compte de trésorerie par défaut.", journal.display_name))
            # Cash desks and mobile money wallets cannot go below zero;
            # bank accounts may be overdrawn.
            if transfer.journal_from_id.type == "cash":
                available = transfer._get_journal_balance(transfer.journal_from_id, transfer.date)
                if float_compare(transfer.amount, available, precision_rounding=transfer.currency_id.rounding) > 0:
                    raise UserError(_(
                        "Solde insuffisant sur %(journal)s : disponible %(available)s, demandé %(amount)s.",
                        journal=transfer.journal_from_id.display_name,
                        available=transfer.currency_id.format(available),
                        amount=transfer.currency_id.format(transfer.amount),
                    ))
            move = self.env["account.move"].create(transfer._prepare_move_vals())
            move.action_post()
            transfer.write({"move_id": move.id, "state": "posted"})
            transfer._message_log(body=_("Écriture %s générée et validée.", move._get_html_link()))
        return True

    def action_cancel(self):
        for transfer in self:
            if transfer.state == "cancel":
                continue
            move = transfer.move_id
            if move and move.state == "posted":
                move.button_draft()
            if move and move.state == "draft":
                move.button_cancel()
            transfer.state = "cancel"
            if move:
                transfer._message_log(body=_("Écriture %s annulée.", move._get_html_link()))
        return True

    def action_draft(self):
        for transfer in self:
            if transfer.state != "cancel":
                raise UserError(_("Seul un transfert annulé peut être remis en brouillon."))
            transfer.write({"state": "draft", "move_id": False})
        return True

    def action_open_move(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Écriture comptable"),
            "res_model": "account.move",
            "res_id": self.move_id.id,
            "view_mode": "form",
        }
