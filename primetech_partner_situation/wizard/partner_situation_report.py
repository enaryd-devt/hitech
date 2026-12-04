from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PartnerSituationWizard(models.TransientModel):
    _name = "primetech.partner.situation.wizard"
    _description = "Situation périodique des partenaires"

    date_from = fields.Date(string="Du", required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Au", required=True, default=fields.Date.context_today)
    partner_type = fields.Selection([
        ("all", "Clients et fournisseurs"),
        ("customer", "Clients (comptes à recevoir)"),
        ("supplier", "Fournisseurs (comptes à payer)"),
    ], string="Partenaires", default="all", required=True)
    scope = fields.Selection([
        ("moved", "Comptes mouvementés sur la période"),
        ("all", "Tous les comptes partenaires"),
    ], default="moved", required=True, string="Comptes à afficher")
    partner_ids = fields.Many2many("res.partner", string="Partenaires choisis",
                                   help="Vide : tous les partenaires.")
    account_ids = fields.Many2many("account.account", string="Comptes partenaires",
                                   domain="[('deprecated', '=', False), ('account_type', 'in', ('asset_receivable', 'liability_payable'))]",
                                   help="Vide : tous les comptes clients et fournisseurs.")
    sort_by = fields.Selection([
        ("alpha", "Alphabétique (partenaire)"),
        ("date", "Chronologique (premier mouvement)"),
        ("balance_asc", "Solde croissant"),
        ("balance_desc", "Solde décroissant"),
    ], string="Trier par", default="alpha", required=True)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_("La date de début doit précéder la date de fin."))

    def _accounts(self):
        if self.account_ids:
            return self.account_ids
        types = {"customer": ("asset_receivable",), "supplier": ("liability_payable",)}.get(
            self.partner_type, ("asset_receivable", "liability_payable"))
        return self.env["account.account"].search([("deprecated", "=", False), ("account_type", "in", types)])

    @staticmethod
    def _kind(line):
        if line.payment_id:
            return _("Règlement")
        if line.move_id.move_type in ("in_invoice", "in_receipt"):
            return _("Achat")
        if line.move_id.move_type == "in_refund":
            return _("Avoir fournisseur")
        if line.move_id.move_type in ("out_invoice", "out_receipt"):
            return _("Vente")
        if line.move_id.move_type == "out_refund":
            return _("Avoir client")
        return _("Opération diverse")

    def _data(self):
        self.ensure_one()
        MoveLine = self.env["account.move.line"]
        base = [("parent_state", "=", "posted"), ("company_id", "=", self.env.company.id),
                ("partner_id", "!=", False), ("account_id", "in", self._accounts().ids)]
        if self.partner_ids:
            base.append(("partner_id", "in", self.partner_ids.ids))
        lines = MoveLine.search(base + [("date", ">=", self.date_from), ("date", "<=", self.date_to)],
                                order="partner_id, date, id")
        if self.scope == "all":
            partners = MoveLine.search(base + [("date", "<=", self.date_to)]).partner_id
        else:
            partners = lines.partner_id
        opening = defaultdict(float)
        for group in MoveLine._read_group(base + [("partner_id", "in", partners.ids), ("date", "<", self.date_from)],
                                          ["partner_id"], ["balance:sum"]):
            opening[group[0].id] = group[1] or 0.0
        rows = defaultdict(lambda: {"debit": 0.0, "credit": 0.0, "payments": set(), "accounts": set(), "transactions": []})
        for line in lines:
            row = rows[line.partner_id.id]
            row["debit"] += line.debit
            row["credit"] += line.credit
            row["accounts"].add(line.account_id.display_name)
            payment = line.payment_id.journal_id.display_name if line.payment_id else "—"
            if line.payment_id:
                row["payments"].add(payment)
            row["transactions"].append({
                "kind": self._kind(line),
                "date": line.date,
                "document": line.move_id.name or line.move_id.ref or "—",
                "label": line.name or line.move_id.ref or "",
                "account": line.account_id.display_name,
                "payment": payment,
                "debit": line.debit,
                "credit": line.credit,
                "net": line.balance,
            })
        result = []
        for partner in partners:
            row = rows[partner.id]
            balance = opening[partner.id] + row["debit"] - row["credit"]
            running = opening[partner.id]
            transactions = sorted(row["transactions"], key=lambda item: (item["date"], item["document"]))
            for transaction in transactions:
                running += transaction["net"]
                transaction["running"] = running
                transaction["date"] = fields.Date.to_string(transaction["date"])
            result.append({
                "partner": partner.display_name,
                "accounts": ", ".join(sorted(row["accounts"])) or "—",
                "payments": ", ".join(sorted(row["payments"])) or "—",
                "opening_balance": opening[partner.id], "debit": row["debit"], "credit": row["credit"],
                "balance": balance, "transactions": transactions,
            })
        result.sort(key=lambda item: item["partner"].lower())
        if self.sort_by == "date":
            result.sort(key=lambda item: (not item["transactions"],
                                          item["transactions"][0]["date"] if item["transactions"] else ""))
        elif self.sort_by == "balance_asc":
            result.sort(key=lambda item: item["balance"])
        elif self.sort_by == "balance_desc":
            result.sort(key=lambda item: item["balance"], reverse=True)
        selection = lambda field: dict(self._fields[field].selection)[self[field]]
        return {
            "date_from": self.date_from.strftime("%d/%m/%Y"), "date_to": self.date_to.strftime("%d/%m/%Y"),
            "scope": selection("scope"), "partner_type": selection("partner_type"), "sort_by": selection("sort_by"),
            "lines": result,
            "totals": {key: sum(item[key] for item in result) for key in ("opening_balance", "debit", "credit", "balance")},
            "currency": self.env.company.currency_id.name,
            "generated_by": self.env.user.name,
            "print_date": fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M"),
        }

    def action_print(self):
        self.ensure_one()
        return self.env.ref("primetech_partner_situation.action_partner_situation_report").report_action(self)

    def action_preview(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/report/html/primetech_partner_situation.partner_situation_report/%s" % self.id,
            "target": "new",
        }


class PartnerSituationReport(models.AbstractModel):
    _name = "report.primetech_partner_situation.partner_situation_report"
    _description = "Données du rapport de situation des partenaires"

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env["primetech.partner.situation.wizard"].browse(docids).exists()
        wizard.ensure_one()
        return {"doc_ids": wizard.ids, "doc_model": wizard._name, "docs": wizard,
                "report_data": wizard._data(), "company": self.env.company, "fmt": self._format_amount}

    @staticmethod
    def _format_amount(value):
        """1234567 -> « 1 234 567 » ; 1234.5 -> « 1 234,50 » (décimales seulement si utiles)."""
        value = round(value or 0.0, 2)
        text = "{:,.0f}".format(value) if value == int(value) else "{:,.2f}".format(value).replace(".", "#")
        return text.replace(",", " ").replace("#", ",")
