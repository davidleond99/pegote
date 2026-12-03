from urllib.parse import urlencode

from odoo import http
from odoo.http import request

from odoo.addons.web.controllers.home import Home
from odoo.addons.web.controllers.utils import ensure_db, is_user_internal

CLIENT_LOGIN = "/web/login"
TEAM_LOGIN = "/equipo"

# Avisos al rechazar un acceso por el formulario equivocado (?pg_aviso=…).
NOTICES = {
    "solo_equipo": (
        "error",
        "Este acceso es solo para el equipo de Pegote. Si tienes un pedido, entra desde el acceso de clientes.",
    ),
    "usa_equipo": ("message", "Eres del equipo de Pegote: entra desde aquí."),
}


class PegoteHome(Home):
    """Dos accesos sobre la misma base de datos.

    - Clientes (portal): ``/web/login``, el de siempre, al que llevan los enlaces y correos.
    - Equipo (internos): ``/equipo``. El backoffice (``/odoo``) sin sesión lleva aquí.

    Cada formulario solo admite su tipo de usuario: si no encaja, se cierra la sesión recién
    abierta y se manda al acceso correcto con un aviso. La comprobación solo se hace cuando
    el login viene de uno de los dos formularios (``request.pegote_login_kind``), no en el
    resto de usos de ``_login_redirect`` (segundo factor, registro, cambio de usuario).
    """

    @http.route()
    def index(self, s_action=None, db=None, **kw):
        if not request.session.uid:
            return request.redirect_query(CLIENT_LOGIN, query=request.params)
        return super().index(s_action=s_action, db=db, **kw)

    @http.route()
    def web_client(self, s_action=None, **kw):
        if not request.session.uid:
            ensure_db()
            return request.redirect_query(TEAM_LOGIN, query={"redirect": request.httprequest.full_path}, code=303)
        return super().web_client(s_action=s_action, **kw)

    @http.route()
    def web_login(self, redirect=None, **kw):
        kind = getattr(request, "pegote_login_kind", None) or "client"
        request.pegote_login_kind = kind
        response = super().web_login(redirect=redirect, **kw)
        if not response.is_qweb:
            return response
        qcontext = response.qcontext
        qcontext["pg_login_kind"] = kind
        qcontext["pg_login_action"] = TEAM_LOGIN if kind == "team" else CLIENT_LOGIN
        if kind == "team":
            qcontext["signup_enabled"] = False
        notice = NOTICES.get(request.params.get("pg_aviso"))
        if notice and request.httprequest.method == "GET":
            key, text = notice
            qcontext[key] = text
        return response

    @http.route(TEAM_LOGIN, type="http", auth="none", readonly=False, sitemap=False)
    def pegote_team_login(self, redirect=None, **kw):
        ensure_db()
        if request.httprequest.method == "GET" and request.session.uid and is_user_internal(request.session.uid):
            return request.redirect(redirect or "/odoo")
        request.pegote_login_kind = "team"
        return self.web_login(redirect=redirect, **kw)

    def _login_redirect(self, uid, redirect=None):
        kind = getattr(request, "pegote_login_kind", None)
        if kind:
            internal = is_user_internal(uid)
            if kind == "team" and not internal:
                return self._pegote_reject(TEAM_LOGIN, {"pg_aviso": "solo_equipo"})
            if kind == "client" and internal:
                query = {"pg_aviso": "usa_equipo", "login": request.params.get("login", "")}
                if redirect:
                    query["redirect"] = redirect
                return self._pegote_reject(TEAM_LOGIN, query)
        return super()._login_redirect(uid, redirect=redirect)

    def _pegote_reject(self, path, query):
        """Deshace la sesión recién abierta (completa o a falta del segundo factor)."""
        request.session.logout(keep_db=True)
        return f"{path}?{urlencode(query)}"
