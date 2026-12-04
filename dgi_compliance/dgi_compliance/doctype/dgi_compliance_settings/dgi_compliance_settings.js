frappe.ui.form.on("DGI Compliance Settings", {
    refresh(frm) {
        // ---- v5.3.0: canal prioritaire + MCF a valider ----
        if (frm.doc.primary_channel) {
            frm.dashboard.set_headline_alert(
                __("Canal prioritaire : {0}. L'autre canal sert de secours automatique, seulement quand le canal prioritaire n'a certainement pas recu la facture (selon la politique de chaque point de vente).",
                    [frappe.utils.escape_html(frm.doc.primary_channel)]),
                frm.doc.primary_channel === "MCF" ? "blue" : "green");
        }
        frappe.db.count("DGI MCF Device", { filters: { status: ["in", ["Detecte", "Declare", "A revalider"]] } }).then((n) => {
            frm.add_custom_button(__("MCF a valider ({0})", [n]), () =>
                frappe.set_route("List", "DGI MCF Device", { status: ["in", ["Detecte", "Declare", "A revalider"]] }), __("MCF"));
        });
        // v5.3.1: the search really reads the MCF plugged into THIS computer (Web Serial, no fiscal effect)
        frm.add_custom_button(__("Rechercher un MCF (sur ce PC)"), () => dgi_search_mcf(), __("MCF"));
        // v5.3.2: state of every MCF (last connection test, DGI connection) and the page Poste MCF
        frm.add_custom_button(__("Statut des MCF"), () => frappe.set_route("List", "DGI MCF Device"), __("MCF"));
        frm.add_custom_button(__("Poste MCF"), () => frappe.set_route("dgi-mcf-station"), __("MCF"));
        frm.add_custom_button(__("Journal des transmissions"), () => frappe.set_route("List", "DGI Fiscal Operation"), __("MCF"));
        // v5.4.0: who initiates / who approves, and whether two distinct persons exist for each control
        frm.add_custom_button(__("Controler la separation des taches"), () => frappe.call({
            method: "dgi_compliance.fiscal.approvals.separation_report", callback: (r) => {
                const m = r.message || {};
                const esc = frappe.utils.escape_html;
                const rows = (m.controls || []).map((c) => `<tr class="${c.ok ? "" : "danger"}"><td>${esc(c.action)}</td>
                    <td>${c.rule_on ? __("Oui") : __("Non (auto-approbation journalisee)")}</td>
                    <td>${esc((c.initiators || []).join(", ") || "-")}</td><td>${esc((c.approvers || []).join(", ") || "-")}</td>
                    <td>${c.ok ? "OK" : __("Impossible : une seule personne")}</td></tr>`).join("");
                frappe.msgprint({ title: __("Separation des taches"), wide: true, indicator: m.ok ? "green" : "red",
                    message: `<table class="table table-bordered table-condensed"><thead><tr><th>${__("Action")}</th><th>${__("Deux personnes")}</th>
                        <th>${__("Initie par")}</th><th>${__("Approuve par (DGI Fiscal Manager / DGI Approbateur)")}</th><th></th></tr></thead><tbody>${rows}</tbody></table>
                        <p class="text-muted">${__("Comptes techniques (passerelles, agent MCF), jamais approbateurs ni comptes comme personnes : {0}", [esc((m.technical_accounts || []).join(", ") || "-")])}</p>` });
            } }), __("MCF"));
        const grp = __("DGI");

        const run = (method, args, freezeMsg, done) => {
            frappe.dom.freeze(freezeMsg);
            frappe.call({
                method, args: args || {},
                callback: (r) => { frappe.dom.unfreeze(); done && done(r.message || {}); },
                error: () => frappe.dom.unfreeze(),
            });
        };

        const refreshCatalog = (catalog, label) => {
            run("dgi_compliance.edef.sync.refresh_catalog", { catalog },
                __("Mise a jour: {0}...", [label]), (m) => {
                    frappe.show_alert({
                        message: __("{0}: {1} ligne(s) mises a jour", [label, m.count || 0]),
                        indicator: m.errors ? "orange" : "green",
                    });
                    if (m.errors) frappe.msgprint({ title: __("Erreurs"),
                        message: frappe.utils.escape_html((m.errors || []).join("; ")), indicator: "orange" });
                });
        };

        // ----- Test connection (live) -----
        frm.add_custom_button(__("Tester la connexion DGI"), () => {
            run("dgi_compliance.edef.sync.test_connection", {}, __("Test de connexion DGI..."), (m) => {
                const ok = m.ok && (m.service_status !== false);
                const lines = [
                    `<b>HTTP:</b> ${m.status_code || "-"}`,
                    `<b>Service:</b> ${m.service_status}`,
                    `<b>NIF:</b> ${frappe.utils.escape_html(m.nif || "-")}`,
                    `<b>NIM:</b> ${frappe.utils.escape_html(m.nim || "-")}`,
                    `<b>Version e-DEF:</b> ${frappe.utils.escape_html(m.version || "-")}`,
                    `<b>Jeton valide jusqu'au:</b> ${frappe.utils.escape_html(m.tokenValid || "-")}`,
                    `<b>Heure serveur:</b> ${frappe.utils.escape_html(m.serverDateTime || "-")}`,
                    `<b>Points de vente:</b> ${m.pos_count || 0}`,
                ];
                if (m.error) lines.push(`<b style="color:var(--red-500)">Erreur:</b> ${frappe.utils.escape_html(m.error)}`);
                if (m.warning) lines.push(`<b style="color:var(--orange-500)">${__("Attention")}:</b> ${frappe.utils.escape_html(m.warning)}`);
                frappe.msgprint({
                    title: ok ? __("Connexion DGI reussie") : __("Connexion DGI: probleme"),
                    message: lines.join("<br>"), indicator: ok ? (m.warning ? "orange" : "green") : "red",
                });
            });
        }, grp);

        // ----- Global sync (everything) -----
        frm.add_custom_button(__("Synchroniser TOUT"), () => {
            run("dgi_compliance.edef.sync.sync_now", {}, __("Synchronisation complete..."), (s) => {
                const lines = [
                    `Points de vente: ${s.emcf || 0}`, `Types client: ${s.clientTypes || 0}`,
                    `Types article: ${s.itemTypes || 0}`, `Types facture: ${s.invoiceTypes || 0}`,
                    `Types paiement: ${s.paymentTypes || 0}`, `Types reference: ${s.referenceTypes || 0}`,
                    `Groupes de taxe: ${s.taxGroups || 0}`, `Taux de change: ${s.currencyRates || 0}`,
                ];
                if (s.errors && s.errors.length) lines.push(`<b style="color:var(--red-500)">Erreurs:</b> ${frappe.utils.escape_html(s.errors.join("; "))}`);
                frappe.msgprint({ title: __("Synchronisation terminee"), message: lines.join("<br>"),
                    indicator: (s.errors && s.errors.length) ? "orange" : "green" });
                frm.reload_doc();
            });
        }, grp);

        // ----- v5.0.0: statistical reports X / Z / A -----
        frm.add_custom_button(__("Rapports X / Z / A"), () => frappe.set_route("List", "DGI Rapport Fiscal"), __("Rapports"));
        frm.add_custom_button(__("Factures en attente de normalisation"),
            () => frappe.set_route("query-report", "Factures en attente de normalisation"), __("Rapports"));

        // ----- Individual updates (one button each) -----
        frm.add_custom_button(__("MAJ Points de vente"), () => {
            run("dgi_compliance.edef.sync.refresh_points_of_sale", {}, __("Mise a jour des points de vente..."), (m) => {
                frappe.show_alert({ message: __("Points de vente: {0} mis a jour", [m.count || 0]),
                    indicator: m.errors ? "orange" : "green" });
                if (m.errors) frappe.msgprint({ title: __("Erreurs"),
                    message: frappe.utils.escape_html((m.errors || []).join("; ")), indicator: "orange" });
            });
        }, grp);
        frm.add_custom_button(__("MAJ Types d'article"), () => refreshCatalog("Item Type", __("Types d'article")), grp);
        frm.add_custom_button(__("MAJ Types de client"), () => refreshCatalog("Client Type", __("Types de client")), grp);
        frm.add_custom_button(__("MAJ Types de facture"), () => refreshCatalog("Invoice Type", __("Types de facture")), grp);
        frm.add_custom_button(__("MAJ Groupes de taxe"), () => refreshCatalog("Tax Group", __("Groupes de taxe")), grp);

        // ----- Diagnostic: unmapped tax templates (v3.5) -----
        frm.add_custom_button(__("Verifier le mapping taxes"), () => {
            run("dgi_compliance.dgi_compliance.doctype.dgi_compliance_settings.dgi_compliance_settings.check_tax_group_mapping",
                {}, __("Verification du mapping taxes..."), (m) => {
                    const itt = m.unmapped_item_tax_templates || [];
                    const stt = m.unmapped_sales_taxes_templates || [];
                    const esc = (s) => frappe.utils.escape_html(s);
                    const lines = [
                        `<b>${__("Mappings configures")}:</b> ${m.mapped_count || 0}`,
                        `<b>${__("Default Tax Group")}:</b> ${esc(m.default_tax_group || "A")}`,
                    ];
                    if (itt.length) lines.push(`<b>${__("Modeles de taxe d'article NON mappes")}:</b><br>&bull; ${itt.map(esc).join("<br>&bull; ")}`);
                    if (stt.length) lines.push(`<b>${__("Modeles Taxes et Frais de Vente NON mappes")}:</b><br>&bull; ${stt.map(esc).join("<br>&bull; ")}`);
                    if (!itt.length && !stt.length) lines.push(__("Tous les modeles de taxe actifs sont mappes."));
                    frappe.msgprint({
                        title: (itt.length || stt.length) ? __("Mapping taxes incomplet") : __("Mapping taxes OK"),
                        message: lines.join("<br><br>"),
                        indicator: (itt.length || stt.length) ? "orange" : "green",
                    });
                });
        }, grp);

        // ----- Tax set-up: tax categories, templates per group, matrix H (System Manager) -----
        if (frappe.user.has_role("System Manager")) {
            frm.add_custom_button(__("Nettoyer les categories de taxe"), () => dgi_tax_category_cleanup(), grp);
            frm.add_custom_button(__("Creer les modeles par groupe"), () => dgi_group_templates(frm), grp);
        }
        frm.add_custom_button(__("Matrice H (type de facture x groupe)"), () =>
            frappe.set_route("List", "DGI Validation Matrix", { matrix_type: "H - Invoice Type / Tax Group" }), grp);

        // ----- Logs -----
        frm.add_custom_button(__("Purger les logs DGI"), () => {
            frappe.confirm(__("Supprimer les DGI Exchange Log plus anciens que la retention configuree ?"), () => {
                run("dgi_compliance.edef.audit.purge_now", {}, __("Purge..."), (m) => {
                    frappe.show_alert({ message: __("{0} log(s) supprime(s)", [m.deleted || 0]), indicator: "green" });
                });
            });
        }, grp);
    },
});


// ---------------------------------------------------------------------------- v5.3.1
// "Rechercher un MCF (sur ce PC)": ERPNext (cloud) does not see the USB ports, but the browser of the
// computer where the MCF is plugged in does (Web Serial, Chrome / Edge). The MCF is read without fiscal
// effect (C1h state, 2Bh taxpayer, C2h DGI connection), shown, and can be proposed ('Detecte'). It is
// never activated here: a DGI Fiscal Manager validates it on DGI MCF Device (another person when the
// two-person rule is on).
function dgi_search_mcf() {
    const esc = frappe.utils.escape_html;
    if (!frappe.user.has_role(["System Manager", "DGI Fiscal Manager"])) {
        frappe.msgprint({
            title: __("Rechercher un MCF"), indicator: "orange",
            message: __("Reserve au role <b>DGI Fiscal Manager</b> (ou System Manager). Un caissier utilise la page <b>Poste MCF</b> (/app/dgi-mcf-station)."),
        });
        return;
    }
    if (!("serial" in navigator) || !window.isSecureContext) {
        frappe.msgprint({
            title: __("Rechercher un MCF"),
            indicator: "orange",
            message: __("Ce navigateur ne peut pas lire un port serie. Ouvrez ERPNext dans <b>Google Chrome</b> ou <b>Microsoft Edge</b> a jour, en <b>HTTPS</b>, sur l'ordinateur ou le MCF est branche, puis cliquez de nouveau sur <b>Rechercher un MCF (sur ce PC)</b>. Vous pouvez aussi utiliser la page <b>Poste MCF</b> (/app/dgi-mcf-station)."),
        });
        return;
    }
    frappe.require(["/assets/dgi_compliance/js/dgi_mcf.js", "/assets/dgi_compliance/js/dgi_mcf_desk.js"], async () => {
        let port;
        try {
            port = await navigator.serial.requestPort({});
        } catch (e) {
            if (e && e.name === "NotFoundError") return;            // window closed without choosing
            frappe.msgprint({ title: __("Rechercher un MCF"), indicator: "red", message: esc((e && e.message) || String(e)) });
            return;
        }
        frappe.dom.freeze(__("Lecture du MCF (sans effet fiscal)..."));
        let read;
        try {
            // C1h, C2h, 2Bh I0..I4; the port is closed after the reading (v5.3.2: DGIMCFDesk.read_port)
            read = await DGIMCFDesk.read_port(port, { taxpayer: true });
        } catch (e) {
            const msg = String((e && e.message) || e);
            frappe.msgprint({
                title: __("Aucun MCF lu sur ce port"), indicator: "red",
                message: /open|ouvr|busy|Access/i.test(msg)
                    ? __("Le port est deja utilise (page Poste MCF ouverte dans un autre onglet, ou autre programme). Fermez-le puis recommencez.") + "<br><small>" + esc(msg) + "</small>"
                    : __("Le port choisi ne repond pas comme un MCF (protocole SFE-MCF, 115200 bit/s). Verifiez le port COM dans le Gestionnaire de peripheriques.") + "<br><small>" + esc(msg) + "</small>",
            });
            return;
        } finally {
            frappe.dom.unfreeze();
        }
        dgi_show_mcf(read);
    });
}

async function dgi_show_mcf(read) {
    const { st, tp, srv, port } = read;
    const esc = frappe.utils.escape_html;
    const companies = await frappe.db.get_list("Company", { fields: ["name", "tax_id"], limit: 100 });
    const owner = companies.find((c) => String(c.tax_id || "").replace(/\s/g, "").toUpperCase() === String(st.nif || "").toUpperCase());
    const gs = DGIMCF.groupsSummary(st);
    const h = (v) => esc(v == null ? "" : String(v));
    const rows = [                                   // [label, already-escaped HTML]
        [__("Port"), h(port)],
        [__("MID (NID-activation)"), h(st.mid)], [__("NID"), h(st.nid)],
        [__("NIF du MCF"), h(st.nif) + (owner ? ` <span class="text-success">(${h(owner.name)})</span>`
            : ` <span class="text-danger">(${h(__("aucune societe avec ce NIF"))})</span>`)],
        [__("Date du MCF"), h(DGIMCFDesk.mcf_dt_user(st.dt))],
        [__("Compteurs (total / ventes / avoirs)"), h(`${st.tc} / ${st.fvc} / ${st.frc}`)],
        [__("Groupes de taxation ({0})", [st.group_count]), h(gs.rates)
            + ` <small class="${gs.v1 ? "text-danger" : "text-muted"}">(${h(__(gs.note))})</small>`],
        [__("Facture ouverte"), h(st.invoice_open ? __("Oui") : __("Non"))],
        [__("Etat"), h((st.flags || []).length ? st.flags.join(", ") : "OK")],
        [__("Connexion DGI (C2h)"), DGIMCFDesk.c2h_html(srv, st.dt)],
        // 2Bh fields as defined by protocol SFE-MCF v1.0 (I0 name, I1 address, I2 city, I3 phone, I4 e-mail):
        // shown one by one so that an MCF configured otherwise is visible before validation
        [__("Contribuable (2Bh)"), [["I0", __("Nom")], ["I1", __("Adresse")], ["I2", __("Ville")], ["I3", __("Telephone")],
            ["I4", __("E-mail")]].map(([k, l]) => `${h(l)} : ${h(tp[k] || "-")}`).join("<br>")],
    ];
    const table = `<table class="table table-bordered table-sm">${rows.map(([k, v]) =>
        `<tr><td style="width:38%">${h(k)}</td><td>${v}</td></tr>`).join("")}</table>`;
    if (!st || !st.nid) {
        frappe.msgprint({ title: __("Aucun MCF lu sur ce port"), indicator: "red",
            message: __("Le MCF a repondu sans NID lisible : il ne peut pas etre propose.") });
        return;
    }
    const known = await frappe.db.get_value("DGI MCF Device", { name: st.nid }, "status")
        .then((r) => r.message && r.message.status, () => null);
    // v5.3.2: an MCF already validated is not proposed again: the reading is recorded as a connection test
    const to_validate = ["Detecte", "Declare", "A revalider"].includes(known);
    const tested = known && !to_validate;
    const note = !known ? ""
        : tested ? __("Ce MCF existe deja dans ERPNext (etat : {0}). Enregistrez cette lecture comme test de connexion : ERPNext compare le NID, le MID valide, le NIF de la societe, les taux et le poste du point de vente.", [esc(__(known))])
            : __("Ce MCF existe deja dans ERPNext (etat : {0}) et attend une validation. 'Mettre a jour la proposition' enregistre les valeurs lues ; la validation se fait sur la fiche MCF.", [esc(__(known))]);
    const d = new frappe.ui.Dialog({
        title: __("MCF lu sur ce PC (sans effet fiscal)"),
        size: "large",
        fields: [
            { fieldtype: "HTML", fieldname: "info", options: table + (note ? `<div class="alert alert-info">${note}</div>` : "") },
            { fieldtype: "Link", fieldname: "point_of_sale", options: "DGI Point of Sale", label: __("Point de vente prevu (facultatif)"),
              hidden: tested ? 1 : 0 },
        ],
        primary_action_label: tested ? __("Enregistrer ce test de connexion") : (known ? __("Mettre a jour la proposition") : __("Proposer ce MCF")),
        primary_action: async (v) => {
            if (tested) {
                d.hide();
                await DGIMCFDesk.test({ read, nid: st.nid, origin: __("Parametres - Rechercher un MCF") });
                return;
            }
            const observation = Object.assign(DGIMCFDesk.observation(read), {
                taxpayer_name: tp.I0 || "", taxpayer_address: [tp.I1, tp.I2].filter(Boolean).join(", "),
                taxpayer_phone: tp.I3 || "", taxpayer_email: tp.I4 || "" });
            const r = await frappe.xcall("dgi_compliance.fiscal.registry.propose_from_browser",
                { observation: JSON.stringify(observation), point_of_sale: v.point_of_sale || null });
            d.hide();
            frappe.msgprint({
                title: __("MCF propose"), indicator: "green",
                message: __("MCF {0} enregistre (etat : {1}). Il n'est pas actif : un responsable fiscal doit le valider (DGI MCF Device > Valider ce MCF), en comparant les valeurs lues.", [esc(r.nid), esc(__(r.status))]),
                primary_action: { label: __("Ouvrir le MCF"), action: () => frappe.set_route("Form", "DGI MCF Device", r.nid) },
            });
        },
        secondary_action_label: known ? __("Ouvrir la fiche MCF") : undefined,
        secondary_action: known ? () => { d.hide(); frappe.set_route("Form", "DGI MCF Device", st.nid); } : undefined,
    });
    d.show();
}



// ---------------------------------------------------------------------------- tax set-up tools
// "Nettoyer les categories de taxe": preview first, then confirmation (edef.tax_setup).
function dgi_tax_category_cleanup() {
    const esc = frappe.utils.escape_html;
    const M = "dgi_compliance.edef.tax_setup.";
    const list = (items) => items.length ? "<ul>" + items.map((x) => `<li>${x}</li>`).join("") + "</ul>" : "";
    const render = (p) => {
        const parts = [];
        parts.push(`<p><b>${__("Categorie principale")}</b> : ${esc(p.main_category || "-")} — ${__("ses lignes dans l'onglet Taxe des articles sont gardees (categorie videe) ; sur un article qui en a une, les lignes des autres categories sont supprimees.")}</p>`);
        parts.push(`<p><b>${__("Fiches dont la categorie sera videe")}</b></p>` + (list((p.records || []).map((r) =>
            `${esc(r.label)} : ${r.count} — ${esc(r.names.join(", "))}${r.count > r.names.length ? " ..." : ""}`)) || `<p>${__("Aucune")}</p>`));
        const it = p.item_tax || {};
        parts.push(`<p><b>${__("Onglet Taxe des articles et groupes d'articles")}</b> : ${it.clear || 0} ${__("ligne(s) videe(s)")}, ${it.delete_count || 0} ${__("ligne(s) supprimee(s)")}</p>`
            + list((it.delete || []).slice(0, 30).map((d) => `${__("supprimee")} : ${esc(d.parent)} — ${esc(d.template)} (${esc(d.category)})`)));
        if ((it.review || []).length) {
            parts.push(`<p class="text-warning"><b>${__("A revoir apres le nettoyage (plusieurs modeles sans categorie : ERPNext prendra le premier)")}</b></p>`
                + list(it.review.map((r) => `${esc(r.parent)} : ${esc(r.templates.join(", "))}`)));
        }
        parts.push(`<p><b>${__("Brouillons")}</b></p>` + (list((p.drafts || []).map((d) => `${esc(d.doctype)} : ${d.count}`)) || `<p>${__("Aucun")}</p>`));
        if ((p.submitted || []).length) {
            parts.push(`<p class="text-muted">${__("Documents valides, gardes tels quels (sans effet)")} : ${esc(p.submitted.map((d) => d.doctype + " " + d.count).join(", "))}</p>`);
        }
        if ((p.tax_rules || []).length) {
            parts.push(`<p class="text-warning"><b>${__("Regles de taxe a revoir a la main (non modifiees)")}</b></p>`
                + list(p.tax_rules.map((r) => `${esc(r.name)} (${esc(r.tax_category)})`)));
        }
        return parts.join("");
    };
    const legacy_options = (p) => (p.legacy_fields || []).map((f) => ({
        label: `${esc(f.dt)} · ${esc(f.label || f.fieldname)} (${esc(f.fieldname)}, ${esc(f.fieldtype)}) — ${f.filled} ${__("valeur(s)")}${f.target ? " → " + esc(f.target) : ""}`,
        value: f.name, checked: 1,
    }));
    frappe.call({ method: M + "tax_category_cleanup_preview", freeze: true }).then((r) => {
        const p = r.message || {};
        const cats = (p.categories || []).map((c) => ({ label: esc(c.name) + (c.disabled ? " (" + __("desactivee") + ")" : ""),
            value: c.name, checked: (p.selected || []).includes(c.name) ? 1 : 0 }));
        const d = new frappe.ui.Dialog({
            title: __("Nettoyer les categories de taxe"), size: "extra-large",
            fields: [
                { fieldtype: "HTML", fieldname: "intro", options: `<p>${__("Les categories de taxe ne servent plus au SFE ; dans ERPNext, elles ecartent sans message le modele de taxe d'un article. Les factures validees ne sont pas modifiees ; les categories sont desactivees, pas supprimees.")}</p>` },
                { fieldtype: "MultiCheck", fieldname: "categories", label: __("Categories a retirer"), options: cats, columns: 4 },
                { fieldtype: "Link", fieldname: "main_category", label: __("Categorie principale"), options: "Tax Category", default: p.main_category },
                { fieldtype: "Button", fieldname: "refresh", label: __("Actualiser l'apercu") },
                { fieldtype: "HTML", fieldname: "preview" },
                { fieldtype: "MultiCheck", fieldname: "legacy_fields", label: __("Champs des premieres versions a retirer (les donnees sont reprises dans le champ actuel s'il est vide ; les colonnes restent en base)"), options: legacy_options(p), columns: 1 },
            ],
            primary_action_label: __("Appliquer"),
            primary_action(values) {
                frappe.confirm(__("Appliquer le nettoyage ? Les fiches listees sont modifiees ; l'operation est journalisee."), () => {
                    frappe.call({ method: M + "tax_category_cleanup_apply", freeze: true, freeze_message: __("Nettoyage..."),
                        args: { categories: JSON.stringify(values.categories || []), main_category: values.main_category || "",
                                legacy_fields: JSON.stringify(values.legacy_fields || []) } }).then((res) => {
                        d.hide();
                        frappe.msgprint({ title: __("Nettoyage termine"), indicator: "green", message: esc((res.message || {}).summary || "") });
                    });
                });
            },
        });
        d.fields_dict.preview.$wrapper.html(render(p));
        d.fields_dict.refresh.$input.on("click", () => {
            frappe.call({ method: M + "tax_category_cleanup_preview", freeze: true,
                args: { categories: JSON.stringify(d.get_value("categories") || []), main_category: d.get_value("main_category") || "" } })
                .then((res) => d.fields_dict.preview.$wrapper.html(render(res.message || {})));
        });
        if (!(p.legacy_fields || []).length) d.set_df_property("legacy_fields", "hidden", 1);
        d.show();
    });
}

// "Creer les modeles par groupe": one item tax template per DGI group, the sales templates HT / TTC and the
// Tax Group Mapping rows; nothing existing is replaced (edef.tax_setup).
function dgi_group_templates(frm) {
    const esc = frappe.utils.escape_html;
    const M = "dgi_compliance.edef.tax_setup.";
    const LABELS = { creer: __("a creer"), relier: __("existe, sera relie"), existe: __("deja relie"), conflit: __("existe, relie a un autre groupe : non modifie") };
    const render = (p) => {
        const rows = (p.groups || []).map((g) => `<tr><td>${esc(g.group)}</td><td>${esc(g.template)}</td><td>${g.rate} %</td><td>${esc(LABELS[g.action] || g.action)}${g.other_group ? " (" + esc(g.other_group) + ")" : ""}</td></tr>`).join("")
            + (p.sales || []).map((s) => `<tr><td>B</td><td>${esc(s.template)}</td><td>16 %${s.included ? " " + __("incluse") : ""}</td><td>${esc(LABELS[s.action] || s.action)}</td></tr>`).join("");
        return `<p>${__("Compte de TVA")} : <b>${esc(p.vat_account || __("introuvable"))}</b></p>
            <table class="table table-bordered table-condensed"><thead><tr><th>${__("Groupe")}</th><th>${__("Modele")}</th><th>${__("Taux")}</th><th>${__("Action")}</th></tr></thead><tbody>${rows}</tbody></table>`;
    };
    const d = new frappe.ui.Dialog({
        title: __("Creer les modeles de taxe par groupe DGI"), size: "large",
        fields: [
            { fieldtype: "Link", fieldname: "company", label: __("Societe"), options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company") },
            { fieldtype: "Link", fieldname: "vat_account", label: __("Compte de TVA (vide : celui des VAT Accounts)"), options: "Account",
              get_query: () => ({ filters: { company: d.get_value("company"), is_group: 0 } }) },
            { fieldtype: "Check", fieldname: "sales_templates", label: __("Creer aussi les modeles de taxes de vente TVA 16 % HT et TTC"), default: 1 },
            { fieldtype: "Button", fieldname: "preview_btn", label: __("Apercu") },
            { fieldtype: "HTML", fieldname: "preview" },
        ],
        primary_action_label: __("Creer"),
        primary_action(values) {
            frappe.call({ method: M + "group_templates_create", args: values, freeze: true, freeze_message: __("Creation...") }).then((r) => {
                const m = r.message || {};
                d.hide();
                frappe.msgprint({ title: __("Modeles par groupe"), indicator: "green",
                    message: __("{0} modele(s) cree(s), {1} correspondance(s) ajoutee(s) dans Tax Group Mapping.", [(m.created || []).length, (m.mapped || []).length]) });
                frm.reload_doc();
            });
        },
    });
    const preview = () => {
        if (!d.get_value("company")) return;
        frappe.call({ method: M + "group_templates_preview", args: d.get_values(true) }).then((r) => d.fields_dict.preview.$wrapper.html(render(r.message || {})));
    };
    d.fields_dict.preview_btn.$input.on("click", preview);
    d.show();
    preview();
}
