from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PrimetechFundTransferReportWizard(models.TransientModel):
    _name = "primetech.fund.transfer.report.wizard"
    _description = "Rapport des transferts de fonds"

    date_from = fields.Date(
        string="Du", required=True, default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_to = fields.Date(string="Au", required=True, default=fields.Date.context_today)
    journal_ids = fields.Many2many(
        "account.journal", string="Journaux",
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]",
        help="Transferts dont la source ou la destination est l'un de ces journaux. Vide : tous.",
    )
    include_cancelled = fields.Boolean(string="Inclure les transferts annulés")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_("La date de début doit être antérieure ou égale à la date de fin."))

    def _get_transfers(self):
        self.ensure_one()
        states = ["posted", "cancel"] if self.include_cancelled else ["posted"]
        domain = [
            ("date", ">=", self.date_from),
            ("date", "<=", self.date_to),
            ("state", "in", states),
            ("company_id", "=", self.company_id.id),
        ]
        if self.journal_ids:
            domain += ["|", ("journal_from_id", "in", self.journal_ids.ids), ("journal_to_id", "in", self.journal_ids.ids)]
        return self.env["primetech.fund.transfer"].search(domain, order="date, id")

    def _get_journal_summary(self, transfers):
        """Outgoing / incoming totals per journal over the posted transfers."""
        summary = {}
        for transfer in transfers.filtered(lambda t: t.state == "posted"):
            for journal, key in ((transfer.journal_from_id, "outgoing"), (transfer.journal_to_id, "incoming")):
                if self.journal_ids and journal not in self.journal_ids:
                    continue
                row = summary.setdefault(journal.id, {"journal": journal, "outgoing": 0.0, "incoming": 0.0, "count": 0})
                row[key] += transfer.amount
                row["count"] += 1
        rows = sorted(summary.values(), key=lambda row: row["journal"].name)
        for row in rows:
            row["net"] = row["incoming"] - row["outgoing"]
        return rows

    def action_print_pdf(self):
        self.ensure_one()
        if not self._get_transfers():
            raise UserError(_("Aucun transfert de fonds ne correspond à ces critères."))
        return self.env.ref("primetech_fund_transfer.action_report_primetech_fund_transfer_period").report_action(self)

    def action_open_list(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Transferts du %(start)s au %(end)s", start=self.date_from.strftime("%d/%m/%Y"), end=self.date_to.strftime("%d/%m/%Y")),
            "res_model": "primetech.fund.transfer",
            "view_mode": "list,form,pivot,graph",
            "domain": [("id", "in", self._get_transfers().ids)],
        }
