import frappe
from frappe import _
from frappe.model.document import Document

# Default priorities per mapping source (lower value = evaluated first).
PRIORITY_ITEM_TEMPLATE = 10    # Modele de taxe d'article (ligne)
PRIORITY_SALES_TEMPLATE = 20   # Modele Taxes et Frais de Vente (facture)
PRIORITY_LEGACY_RATE = 90      # legacy tax_rate rows (deprecated)


def _get(d, k):
    """Uniform accessor for dict-like or Document-like objects (None-safe)."""
    if d is None:
        return None
    if isinstance(d, dict):
        return d.get(k)
    if hasattr(d, "get"):
        return d.get(k)
    return getattr(d, k, None)


def effective_priority(row) -> int:
    """Priority of a mapping row; when empty/0, auto-derive from the mapping source."""
    p = _get(row, "priority")
    try:
        p = int(p or 0)
    except (TypeError, ValueError):
        p = 0
    if p > 0:
        return p
    if _get(row, "item_tax_template"):
        return PRIORITY_ITEM_TEMPLATE
    if _get(row, "sales_taxes_template"):
        return PRIORITY_SALES_TEMPLATE
    return PRIORITY_LEGACY_RATE


class DGIComplianceSettings(Document):
    def validate(self):
        self._validate_primary_channel()
        self._validate_sequence()
        # Security: warn (do not block) when the active e-DEF endpoint is not HTTPS.
        url = self.base_url()
        if url and not url.lower().startswith("https://"):
            frappe.msgprint(_("Avertissement securite DGI: l'URL e-DEF active n'est pas en HTTPS "
                              "({0}). Le jeton transiterait en clair.").format(url),
                            indicator="orange", title=_("Securite"))
        self._validate_tax_group_map()
        self._validate_homologation()
        self._warn_seller_nif()

    def _warn_seller_nif(self):
        """The Seller NIF of the settings is the one sent to the DGI and printed on a single-company site: say so
        when it differs from the NIF (Tax ID) of the company."""
        nif = (self.default_nif or "").strip()
        if not nif:
            return
        companies = frappe.get_all("Company", fields=["name", "tax_id"], limit=2)
        if len(companies) != 1:
            return
        company_nif = (companies[0].tax_id or "").strip()
        if company_nif and company_nif.replace(" ", "").upper() != nif.replace(" ", "").upper():
            frappe.msgprint(
                _("Seller NIF (default) {0} differe du NIF de la societe {1} ({2}). C'est le Seller NIF qui est "
                  "transmis a la DGI et imprime sur les factures : corrigez l'un ou l'autre.").format(
                    nif, companies[0].name, company_nif),
                indicator="orange", title=_("NIF du vendeur"))

    def _validate_homologation(self):
        """v5.5.1 - homologated scope (Note de service n°01/220, VI.2): normalized letters and types."""
        from dgi_compliance import __version__
        from dgi_compliance.edef.homologation import HOMOLOGATED, normalize_version, parse_groups, parse_types
        if (self.homologation_status or "") != HOMOLOGATED:
            return
        try:
            self.homologated_tax_groups = parse_groups(self.homologated_tax_groups)
            self.homologated_invoice_types = ",".join(parse_types(self.homologated_invoice_types))
        except ValueError as e:
            frappe.throw(_("Perimetre homologue : {0}.").format(e), title=_("Homologation DGI"))
        if not self.homologated_tax_groups or not self.homologated_invoice_types:
            frappe.throw(_("Perimetre homologue : indiquez les groupes de taxation et les types de facture couverts par "
                           "l'attestation de conformite."), title=_("Homologation DGI"))
        version = normalize_version(self.homologated_version)
        if version and version != __version__:
            frappe.msgprint(_("La version installee ({0}) differe de la version homologuee ({1}). Une modification qui "
                              "touche aux fonctions fiscales, aux groupes ou aux interfaces DGI est soumise a "
                              "re-homologation avant sa mise en production (Note n°01/220, VI.2).").format(
                                  "HL v" + __version__, "HL v" + version), indicator="orange", title=_("Homologation DGI"))

    def _validate_tax_group_map(self):
        """Integrity of the Tax Group Mapping table:
        * each row must reference EXACTLY ONE source (Item Tax Template OR Sales Taxes Template);
          legacy rate-only rows are tolerated but flagged as deprecated;
        * duplicate sources with a different e-DEF group are blocked (ambiguous mapping);
        * empty priorities are auto-assigned (10 item / 20 invoice) so the order is explicit."""
        from dgi_compliance.edef.calc import is_reserved_group, reserved_label
        if is_reserved_group(self.default_tax_group):
            frappe.throw(_("Default Tax Group {0} : les groupes T a Z sont reserves par la DGI ({1}). Choisissez un "
                           "groupe applicable (A a S).").format(self.default_tax_group, reserved_label(self.default_tax_group)),
                         title=_("Mapping Tax Group"))
        seen = {}
        for row in (self.tax_group_map or []):
            if is_reserved_group(row.edef_tax_group):
                frappe.throw(_("Tax Group Mapping ligne #{0} : le groupe {1} est reserve par la DGI ({2}) ; aucun article "
                               "ne peut y etre enregistre (groupes applicables A a S).").format(
                                   row.idx, row.edef_tax_group, reserved_label(row.edef_tax_group)),
                             title=_("Mapping Tax Group"))
            itt = (row.item_tax_template or "").strip()
            stt = (row.get("sales_taxes_template") or "").strip()
            if itt and stt:
                frappe.throw(
                    _("Tax Group Mapping ligne #{0}: renseignez UN SEUL modele par ligne "
                      "(Modele de taxe d'article OU Modele Taxes et Frais de Vente). "
                      "Creez deux lignes distinctes si les deux doivent etre mappes.").format(row.idx),
                    title=_("Mapping Tax Group"))
            if not itt and not stt:
                if row.tax_rate is None:
                    frappe.throw(
                        _("Tax Group Mapping ligne #{0}: aucune source de mapping. Choisissez un "
                          "Modele de taxe d'article ou un Modele Taxes et Frais de Vente.").format(row.idx),
                        title=_("Mapping Tax Group"))
                frappe.msgprint(
                    _("Tax Group Mapping ligne #{0}: mapping par taux (obsolete). Preferez un "
                      "modele de taxe explicite.").format(row.idx), indicator="orange")
            # auto-assign the priority so the selection order is always visible/explicit
            if not int(row.priority or 0):
                row.priority = effective_priority(row)
            # duplicate detection (same source mapped twice)
            key = ("ITT", itt) if itt else (("STT", stt) if stt else ("RATE", str(row.tax_rate)))
            if key in seen:
                prev = seen[key]
                if prev.edef_tax_group != row.edef_tax_group:
                    frappe.throw(
                        _("Tax Group Mapping: '{0}' est mappe deux fois avec des groupes differents "
                          "(ligne #{1}: {2} / ligne #{3}: {4}). Supprimez le doublon.").format(
                            itt or stt or row.tax_rate, prev.idx, prev.edef_tax_group,
                            row.idx, row.edef_tax_group),
                        title=_("Mapping Tax Group"))
                frappe.msgprint(
                    _("Tax Group Mapping: doublon pour '{0}' (lignes #{1} et #{2}).").format(
                        itt or stt or row.tax_rate, prev.idx, row.idx), indicator="orange")
            else:
                seen[key] = row

    def base_url(self) -> str:
        if (self.environment or "Test") == "Production":
            return (self.base_url_production or "").rstrip("/")
        return (self.base_url_test or "").rstrip("/")

    def get_token(self) -> str:
        # Password fields are decrypted via get_password()
        return self.get_password("token", raise_exception=False) or ""

    # ---- v5.3.0: canal prioritaire (replaces the v4 communication mode) ----

    def primary(self) -> str:
        from dgi_compliance.fiscal.router import default_channel
        return default_channel(self)

    def emcf_configured(self) -> bool:
        """An e-MCF can be called: global token, or a token on a point de vente."""
        if self.get_token():
            return True
        for name in frappe.get_all("DGI Point of Sale", filters={"is_active": 1}, pluck="name"):
            try:
                if frappe.get_doc("DGI Point of Sale", name).get_password("token", raise_exception=False):
                    return True
            except Exception:
                continue
        return False

    def is_mcf_mode(self) -> bool:
        """v4 compatibility: True only when nothing can use the e-MCF (MCF prioritaire and no e-MCF token
        anywhere). The e-MCF jobs (reference sync, token monitoring) are then skipped."""
        return self.primary() == "MCF" and not self.emcf_configured()

    def _validate_primary_channel(self):
        if self.is_new() or not self.has_value_changed("primary_channel"):
            return
        frappe.msgprint(_("Canal prioritaire : {0}. Les points de vente sans derogation ni bascule manuelle "
                          "le suivent ; l'autre canal sert de secours selon leur politique.").format(self.primary_channel),
                        indicator="orange", title=_("Canal prioritaire"))

    def _validate_sequence(self):
        """v5.4.0: reference sequentielle (fiscal.sequence)."""
        from dgi_compliance.fiscal import sequence as S
        self.sequence_scope = self.get("sequence_scope") or S.SCOPE_PVF
        self.sequence_print_label = (self.get("sequence_print_label") or "").strip()[:30] or S.DEFAULT_LABEL
        code = S.validate_code(self.get("sequence_default_code") or S.DEFAULT_CODE,
                               _("Code des factures sans point de vente fiscal"))
        self.sequence_default_code = code
        other = frappe.db.get_value("DGI Point of Sale", {"sequence_code": code})
        if other:
            frappe.throw(_("Le code {0} est deja celui du point de vente {1}.").format(code, other))
        before = self.get_doc_before_save()
        old = before.get("sequence_default_code") if before else None
        if old and old != code and frappe.db.exists("DGI Sequence Entry", {"sequence_code": old, "point_of_sale": ["is", "not set"]}):
            frappe.throw(_("Le code {0} a deja servi a des references : il ne se modifie plus.").format(old))
        if before and (before.get("sequence_scope") or S.SCOPE_PVF) != self.sequence_scope \
                and frappe.db.exists("DGI Sequence Entry", {}):
            frappe.msgprint(_("Portee de la reference modifiee alors que des references existent : de nouvelles series "
                              "commencent (les references deja attribuees ne changent pas)."), indicator="orange",
                            title=_("Reference sequentielle"))

    def on_update(self):
        before = self.get_doc_before_save()
        self._audit_controls(before)
        if before and (before.get("primary_channel") or "") != (self.get("primary_channel") or ""):
            from dgi_compliance.dgi_compliance.doctype.dgi_point_of_sale.dgi_point_of_sale import refresh_active_channels
            from dgi_compliance.gateway.events import log_event
            refresh_active_channels()
            log_event(None, "PRIORITE_MODIFIEE", _("Canal prioritaire general : {0} -> {1} par {2}.").format(
                before.get("primary_channel") or "-", self.primary_channel, frappe.session.user), level="Alerte")

    # v5.4.0: every change of a separation-of-duties rule or of the sequential reference is journalized
    AUDITED = ("station_approval_two_people", "switch_requires_two_people", "sequence_enabled", "sequence_scope",
               "sequence_print_label", "sequence_default_code")

    def _audit_controls(self, before):
        from frappe.utils import cint
        # activation date of the reference: invoices normalized before it (or while it was off) get none
        if cint(self.get("sequence_enabled")) and (not self.get("sequence_start_on")
                                                   or (before and not cint(before.get("sequence_enabled")))):
            from frappe.utils import now_datetime
            self.db_set("sequence_start_on", now_datetime(), update_modified=False)
        if not before:
            return
        changes = [(f, before.get(f), self.get(f)) for f in self.AUDITED if str(before.get(f) or "") != str(self.get(f) or "")]
        if not changes:
            return
        from dgi_compliance.gateway.events import log_event
        weakened = any(f.endswith("two_people") and not cint(new) for f, _old, new in changes)
        log_event(None, "PARAMETRE_CONTROLE", _("Parametres de controle modifies par {0} : {1}.").format(
            frappe.session.user, "; ".join(f"{f} {o!s} -> {n!s}" for f, o, n in changes)),
            level="Alerte" if weakened else "Info", details={"changes": changes, "by": frappe.session.user})

    def payment_type_for(self, mode_of_payment: str, strict: bool = False) -> str | None:
        """Resolve the e-DEF payment type for an ERPNext Mode of Payment (v3.6).

        Same principle as the Tax Group: an existing mapping ALWAYS wins, and the
        Default Payment Type applies ONLY when NO Mode of Payment is specified on
        the payment row. strict=True: a specified-but-unmapped mode returns None so
        the caller can raise an explicit error instead of silently using the default.
        """
        if mode_of_payment:
            for row in (self.payment_mode_map or []):
                if row.erpnext_mode_of_payment == mode_of_payment:
                    return row.edef_payment_type
            if strict:
                return None
        return self.default_payment_type or "ESPECES"

    # ---- Tax Group resolution (v3.5: priority-driven, single table) ----

    def tax_group_rows(self):
        """Mapping rows sorted by (effective priority, table order). Lower priority wins."""
        rows = list(self.tax_group_map or [])
        rows.sort(key=lambda r: (effective_priority(r), int(_get(r, "idx") or 0)))
        return rows

    def tax_group_for(self, item_tax_template: str | None, rate: float | None) -> str:
        """Legacy resolution (line template / rate only). Prefer tax_group_for_invoice()."""
        for row in self.tax_group_rows():
            if item_tax_template and row.item_tax_template == item_tax_template:
                return row.edef_tax_group
        if rate is not None:
            for row in self.tax_group_rows():
                if not row.item_tax_template and row.tax_rate is not None \
                        and abs(float(row.tax_rate) - float(rate)) < 1e-6:
                    return row.edef_tax_group
        return self.default_tax_group or "A"

    def tax_group_for_invoice(self, doc, item=None, strict: bool = False) -> str | None:
        """Resolve the DGI tax group (A-S, specifications v2) for an invoice line.

        v3.5: the resolution is driven by the Priority column of the single mapping table
        (lower value evaluated first). Default priorities keep the documented order:

          1. (prio 10) Item Tax Template of the LINE          -> mapped e-DEF Tax Group;
          2. (prio 20) Sales Taxes and Charges Template of the
                       INVOICE (taxes_and_charges)            -> mapped e-DEF Tax Group;
          3. Default Tax Group ONLY when NO tax is specified on the invoice
             (no line template, no invoice template, no tax rows).

        An existing mapping ALWAYS wins over the default group.
        strict=True: when a tax IS specified but has no mapping, return None so the
        caller can raise an explicit error instead of silently sending the default.
        """
        itt = _get(item, "item_tax_template")
        stt = _get(doc, "taxes_and_charges")

        # Walk the mapping rows in priority order; first row whose source matches wins.
        for row in self.tax_group_rows():
            r_itt = _get(row, "item_tax_template")
            r_stt = _get(row, "sales_taxes_template")
            if r_itt and itt and r_itt == itt:
                return _get(row, "edef_tax_group")
            if r_stt and stt and r_stt == stt:
                return _get(row, "edef_tax_group")

        # Default group only when no tax is specified at all.
        has_tax_rows = bool(_get(doc, "taxes") or [])
        if not itt and not stt and not has_tax_rows:
            return self.default_tax_group or "A"

        # A tax exists on the invoice but no mapping matches.
        if strict:
            return None
        return self.default_tax_group or "A"

    # ---- Native Customer Type <-> DGI Type mapping (Matrix G) ----

    def dgi_types_for_customer_type(self, erpnext_customer_type: str | None) -> list[str]:
        """Return the list of DGI Customer Type codes allowed for a native ERPNext customer_type."""
        if not erpnext_customer_type:
            return []
        ect = str(erpnext_customer_type).strip().lower()
        out = []
        for row in (self.customer_type_map or []):
            if str(row.erpnext_customer_type or "").strip().lower() == ect and row.dgi_customer_type:
                out.append(row.dgi_customer_type)
        return out

    def default_dgi_type_for_customer_type(self, erpnext_customer_type: str | None) -> str | None:
        """Return the DGI code flagged as default for a native customer_type (else the only/first one)."""
        if not erpnext_customer_type:
            return None
        ect = str(erpnext_customer_type).strip().lower()
        rows = [r for r in (self.customer_type_map or [])
                if str(r.erpnext_customer_type or "").strip().lower() == ect and r.dgi_customer_type]
        if not rows:
            return None
        for r in rows:
            if r.get("is_default"):
                return r.dgi_customer_type
        return rows[0].dgi_customer_type if len(rows) == 1 else None

    # ---- Currency matrix (authorized currencies + conversion rule) ----

    def currency_rule_for(self, currency, invoice_type=None):
        """Most specific active rule for (currency, invoice_type): an exact invoice_type wins over
        an 'Any' rule. Returns None when the currency is not listed at all."""
        best, best_spec = None, -1
        for r in (self.currency_rules or []):
            if (r.currency or "") != (currency or ""):
                continue
            it = (r.invoice_type or "Any")
            if it not in ("Any", "", None) and invoice_type and it != invoice_type:
                continue
            spec = 1 if it not in ("Any", "", None) else 0
            if spec > best_spec:
                best, best_spec = r, spec
        return best

    def currency_allowed(self, currency, invoice_type=None) -> bool:
        """True when the currency may be used. No rules configured => allow everything (compat)."""
        if not (self.currency_rules or []):
            return True
        rule = self.currency_rule_for(currency, invoice_type)
        if rule is None:
            return False  # currency absent from the matrix => not allowed
        return bool(rule.is_allowed)


def get_settings() -> "DGIComplianceSettings":
    return frappe.get_cached_doc("DGI Compliance Settings")


@frappe.whitelist()
def check_tax_group_mapping() -> dict:
    """Diagnostic ('Verifier le mapping taxes' button): list the ACTIVE tax templates that have
    no Tax Group mapping. Sending an invoice using one of them would block normalization."""
    frappe.only_for(["System Manager", "Accounts Manager"])
    settings = get_settings()
    mapped_itt = {r.item_tax_template for r in (settings.tax_group_map or []) if r.item_tax_template}
    mapped_stt = {r.get("sales_taxes_template") for r in (settings.tax_group_map or [])
                  if r.get("sales_taxes_template")}
    all_itt = frappe.get_all("Item Tax Template", filters={"disabled": 0}, pluck="name")
    all_stt = frappe.get_all("Sales Taxes and Charges Template", filters={"disabled": 0}, pluck="name")
    return {
        "unmapped_item_tax_templates": sorted(set(all_itt) - mapped_itt),
        "unmapped_sales_taxes_templates": sorted(set(all_stt) - mapped_stt),
        "mapped_count": len(mapped_itt) + len(mapped_stt),
        "default_tax_group": settings.default_tax_group or "A",
    }
