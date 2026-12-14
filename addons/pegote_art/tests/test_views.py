from lxml import etree

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install", "pegote")
class TestOrderViews(TransactionCase):
    """Vistas del pedido (P1.5): formulario con monigotes, tablero por etapa, lista, filtros y menús."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p15", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin_p15", groups="pegote_art.group_pegote_admin")
        cls.customer = cls.env["res.partner"].create({"name": "Cliente P1.5"})
        cls.tematica = cls.env["pegote.tematica"].create({"name": "Temática P1.5"})
        cls.action = cls.env.ref("pegote_art.action_pegote_orders")

    def _views(self, user):
        views = [(view.view_id.id, view.view_mode) for view in self.action.view_ids]
        return (
            self.env["sale.order"]
            .with_user(user)
            .get_views([*views, (self.action.search_view_id.id, "search")])["views"]
        )

    def _fields_in(self, arch):
        return set(etree.fromstring(arch).xpath("//field/@name"))

    # --- Acción y vistas -------------------------------------------------------------

    def test_sale_actions_only_use_defined_view_types(self):
        """Un modo que ya no existe (el mapa, al quitar sale_enterprise) tumba la acción entera."""
        defined = set(self.env["ir.ui.view"].get_view_info())
        actions = self.env["ir.actions.act_window"].search([])
        broken = {
            action.id: sorted(set(action.view_mode.split(",")) - defined)
            for action in actions
            if set(action.view_mode.split(",")) - defined
        }
        self.assertFalse(broken)

    def test_action_opens_board_list_and_form(self):
        self.assertEqual(self.action.view_mode.split(",")[:3], ["kanban", "list", "form"])
        for user in (self.agent, self.admin):
            views = self._views(user)
            kanban = etree.fromstring(views["kanban"]["arch"])
            self.assertEqual(kanban.get("default_group_by"), "pegote_stage")
            for field in ("name", "semana_id", "partner_id", "pegote_size", "tematica_id", "monigote_count"):
                self.assertIn(field, self._fields_in(views["kanban"]["arch"]))
            list_fields = self._fields_in(views["list"]["arch"])
            for field in ("pegote_size", "tematica_id", "monigote_count", "pegote_frame", "semana_id", "pegote_stage"):
                self.assertIn(field, list_fields)

    def test_form_has_stage_bar_and_monigotes(self):
        form = etree.fromstring(self._views(self.agent)["form"]["arch"])
        (statusbar,) = form.xpath("//header/field[@widget='statusbar']")
        self.assertEqual(statusbar.get("name"), "pegote_stage")
        self.assertNotIn("cancelled", statusbar.get("statusbar_visible"))
        self.assertTrue(form.xpath("//page[@name='pegote_monigotes']/field[@name='monigote_ids']"))
        self.assertTrue(form.xpath("//group[@name='pegote_order']//field[@name='tematica_id']"))

    def test_form_hides_unused_sale_fields(self):
        """Alberto, 2026-12-13: fuera vencimiento, tarifa, condiciones de pago, «Otra información»
        y la fase de la conversación (repite la etapa). El origen se ve, pero no se edita."""
        form = etree.fromstring(self._views(self.agent)["form"]["arch"])

        def shown(xpath):
            return [
                node
                for node in form.xpath(xpath)
                if not any(item.get("invisible") in ("1", "True") for item in (node, *node.iterancestors()))
            ]

        for xpath in (
            "//field[@name='validity_date']",
            "//label[@for='pricelist_id']",
            "//field[@name='pricelist_id']",
            "//field[@name='payment_term_id']",
            "//page[@name='other_information']",
            "//field[@name='conversation_phase']",
        ):
            self.assertFalse(shown(xpath), xpath)
        (channel,) = shown("//group[@name='pegote_order']//field[@name='pegote_channel']")
        self.assertIn(channel.get("readonly"), ("1", "True"))

    def test_standard_form_keeps_sale_state_bar(self):
        """En Ventas se mantiene el estado estándar, pero también se ven los datos del encargo."""
        arch = self.env["sale.order"].get_view(self.env.ref("sale.view_order_form").id, "form")["arch"]
        form = etree.fromstring(arch)
        (statusbar,) = form.xpath("//header/field[@widget='statusbar']")
        self.assertEqual(statusbar.get("name"), "state")
        self.assertTrue(form.xpath("//page[@name='pegote_monigotes']"))

    def test_search_filters(self):
        search = etree.fromstring(self._views(self.agent)["search"]["arch"])
        filters = set(search.xpath("//filter/@name"))
        for name in (
            "pegote_open",
            "pegote_pre_confirm",
            "pegote_workshop",
            "pegote_cancelled",
            "pegote_channel_instagram",
            "group_pegote_stage",
            "group_semana",
        ):
            self.assertIn(name, filters)
        self.assertIn("tematica_id", self._fields_in(self._views(self.agent)["search"]["arch"]))

    def test_search_filter_domains(self):
        """Los dominios de los filtros por etapa devuelven los pedidos que dicen."""
        Order = self.env["sale.order"]
        inquiry = Order.create({"partner_id": self.customer.id})
        workshop = Order.create({"partner_id": self.customer.id})
        workshop.write({"pegote_stage": "quote"})
        workshop.with_context(pegote_stage_sync=True).write({"pegote_stage": "pending_payment"})
        workshop.write({"pegote_stage": "confirmed"})
        cancelled = Order.create({"partner_id": self.customer.id})
        cancelled.write({"pegote_stage": "cancelled"})
        orders = inquiry | workshop | cancelled
        search = etree.fromstring(self._views(self.agent)["search"]["arch"])

        def filtered(name):
            (node,) = search.xpath(f"//filter[@name='{name}']")
            return Order.search([("id", "in", orders.ids), *safe_eval(node.get("domain"))])

        self.assertEqual(filtered("pegote_open"), inquiry | workshop)
        self.assertEqual(filtered("pegote_pre_confirm"), inquiry)
        self.assertEqual(filtered("pegote_workshop"), workshop)
        self.assertEqual(filtered("pegote_cancelled"), cancelled)

    # --- Tablero ---------------------------------------------------------------------

    def test_board_columns(self):
        """Las 7 etapas del flujo siempre como columnas; «Cancelado» solo si hay alguno."""
        Order = self.env["sale.order"]
        flow = ["inquiry", "quote", "pending_payment", "confirmed", "production", "shipped", "done"]
        self.assertEqual(Order._group_expand_pegote_stage([], []), flow)
        self.assertEqual(Order._group_expand_pegote_stage(["cancelled"], []), [*flow, "cancelled"])

        order = Order.create({"partner_id": self.customer.id})
        groups = (
            Order.with_user(self.agent)
            .with_context(read_group_expand=True)
            .web_read_group([("id", "=", order.id)], ["pegote_stage"], ["__count"])["groups"]
        )
        self.assertEqual([group["pegote_stage"] for group in groups], flow)

    def test_board_drag_respects_transitions(self):
        """Arrastrar una tarjeta escribe la etapa: las transiciones inválidas se bloquean."""
        order = self.env["sale.order"].with_user(self.agent).create({"partner_id": self.customer.id})
        with self.assertRaises(UserError):
            order.write({"pegote_stage": "production"})
        order.write({"pegote_stage": "quote"})
        self.assertEqual(order.pegote_stage, "quote")

    # --- Formulario ------------------------------------------------------------------

    def test_form_creates_order_with_monigotes(self):
        view = self.env.ref("pegote_art.view_order_form_pegote")
        with Form(self.env["sale.order"].with_user(self.agent), view=view) as form:
            form.partner_id = self.customer
            form.pegote_size = "medium"
            form.tematica_id = self.tematica
            form.pegote_frame = True
            with form.monigote_ids.new() as monigote:
                monigote.name = "Papá"
                monigote.hair_color = "Castaño"
                monigote.clothing = "Camiseta del Betis"
            with form.monigote_ids.new() as monigote:
                monigote.name = "Lucía"
        order = form.record
        self.assertEqual(order.pegote_stage, "inquiry")
        self.assertEqual(order.monigote_ids.mapped("name"), ["Papá", "Lucía"])
        self.assertEqual(order.monigote_ids[1].display_name, "Monigote 2 · Lucía")

    def test_new_monigote_display_name_before_saving(self):
        """En el formulario, un monigote sin guardar no rompe el nombre (aún no tiene posición)."""
        order = self.env["sale.order"].new({"partner_id": self.customer.id})
        monigote = self.env["pegote.monigote"].new({"order_id": order.id, "name": "Abuela"})
        self.assertEqual(monigote.display_name, "Monigote · Abuela")

    # --- Menús -----------------------------------------------------------------------

    def test_menus_by_role(self):
        root = self.env.ref("pegote_art.menu_pegote_root")
        orders = self.env.ref("pegote_art.menu_pegote_orders")
        config = self.env.ref("pegote_art.menu_pegote_config")
        simulator = self.env.ref("pegote_art.menu_pegote_simulator")
        Menu = self.env["ir.ui.menu"]
        agent_menus = Menu.with_user(self.agent)._visible_menu_ids()
        admin_menus = Menu.with_user(self.admin)._visible_menu_ids()
        self.assertTrue({root.id, orders.id, simulator.id} <= agent_menus)
        self.assertNotIn(config.id, agent_menus)
        self.assertTrue({root.id, orders.id, config.id, simulator.id} <= admin_menus)
        # Nombres de la barra lateral del sistema Taller (3c): «Pedidos», «Catálogo» y «Asistente».
        self.assertEqual(orders.with_context(lang="es_ES").name, "Pedidos")
        self.assertEqual(config.with_context(lang="es_ES").name, "Catálogo")
        self.assertEqual(simulator.with_context(lang="es_ES").name, "Asistente")

    def test_tematica_views_for_admin(self):
        views = (
            self.env["pegote.tematica"]
            .with_user(self.admin)
            .get_views([(False, "list"), (False, "form"), (False, "search")])["views"]
        )
        self.assertIn("element_ids", self._fields_in(views["form"]["arch"]))
        general = self.env.ref("pegote_art.action_pegote_tematica_elemento_general")
        rules = self.env["pegote.tematica.elemento"].with_user(self.admin).search(safe_eval(general.domain))
        self.assertTrue(rules)
        self.assertFalse(rules.tematica_id)
