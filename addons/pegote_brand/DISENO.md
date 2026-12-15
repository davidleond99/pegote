# Pegote — sistema de diseño «Taller»

Guía para todo lo que tenga interfaz en Pegote: backoffice (vistas y componentes OWL),
portal, login, página de pago, correos, PDF y textos de cara al cliente.

- **Referencia visual:** `Pegote Sistema Taller.dc.html` (3a marca y paleta · 3b cliente · 3c backoffice).
- **Tokens:** `static/src/scss/tokens.scss`. **Componentes:** `static/src/scss/components.scss`.
- **Nunca un color, radio o fuente sueltos** en SCSS o vistas: siempre el token (`var(--pg-…)`)
  o la clase `.pg-*`. Excepción: correo y PDF, donde no hay variables CSS y se escriben los
  valores de los tokens (con un comentario que lo diga).

## Marca

- **Logo:** el sello de pintura roja (`static/img/logo.png`), siempre circular, en su foto
  original: nunca recoloreado ni redibujado. Junto a él, «pegote» en minúscula, Nunito 800.
- **Lema:** «tu hobby, en lienzo.»
- **Voz:** tuteo, frases cortas y cercanas, como en Instagram. Nada de jerga técnica de cara
  al cliente.

| Contexto | Sello | «pegote» | Clase |
|---|---|---|---|
| Login | 52 px | 20 px | `.pg-brand.pg-brand-lg` |
| Portal y barra lateral | 36 px | 18 px | `.pg-brand` |
| Móvil | 34 px | 17 px | `.pg-brand.pg-brand-sm` |
| Correo | 40 px | 19 px | valores en línea |
| PDF | 56 px | 26 px | `report.scss` |

## Paleta

Base de papel y tinta. El Vino del sello se reserva para **una sola acción principal por
pantalla**. El color lo ponen las fotos de los cuadros.

| Token | Hex | Uso |
|---|---|---|
| `--pg-papel` | `#f5efe6` | tarjetas y paneles (vía `--pg-superficie`) |
| `--pg-lienzo` | `#fbf8f3` | texto claro sobre Tinta; ya no se usa como fondo |
| `--pg-arena` | `#ebe2d6` | rellenos, avatares, chips sin seleccionar |
| `--pg-linea` | `#e3d9cc` | bordes y separadores de 1 px |
| `--pg-piedra` | `#6e635a` | texto secundario, etiquetas |
| `--pg-tinta` | `#2b2622` | texto, botón secundario, chip seleccionado |
| `--pg-vino` | `#a3161f` | acción principal |
| `--pg-lacre` | `#7c0f16` | hover y pulsado del principal |
| `--pg-muted` | `#5d544c` | párrafo atenuado, navegación inactiva |
| `--pg-ghost-border` | `#d9cdbd` | borde del botón con borde |
| `--pg-reserved` | `#c9b9a4` | reservado sin pagar (barras de capacidad) |
| `--pg-white` | `#fff` | fondo de página y campos (vía `--pg-fondo` / `--pg-hundido`), texto sobre Vino |

**Contraste:** todo texto cumple WCAG AA (4,5:1; 3:1 en texto grande). Piedra es `#6e635a`
(la maqueta trae `#7a6f66`, que sobre Papel da 4,28:1). Odoo usa `gray-600`/`gray-700` y el
texto atenuado como color de texto: en `primary_variables.scss` van a Piedra o más oscuro, y los
colores de estado de Odoo y Bootstrap (`text-danger`…) se mapean a los de Pegote. Para comprobar
una pantalla nueva: `node scripts/audit_contrast.mjs` (añádela a la lista del script).

### Fondos: crema sobre blanco

Alberto pidió el 2026-12-10 «invertir el color»: página en blanco y la crema solo para tarjetas
y paneles, como la factura PDF. **Se aparta de la maqueta**, que sigue mandando en estructura,
textos y componentes; solo cambian los fondos. Para fondos se usan **solo** estos tres tokens
(nunca `--pg-papel` ni `--pg-lienzo` directamente; lo vigila `tests/test_assets.py`):

| Token | Valor | Para qué |
|---|---|---|
| `--pg-fondo` | blanco | página, marco, barra lateral, panel principal del backoffice (con borde Línea), cabecera y pie del portal, login |
| `--pg-superficie` | Papel | `.pg-card`, `.pg-panel`, `.pg-box`, `.pg-kpi`, `.pg-row`, columnas y tarjetas del tablero sin agrupar, burbuja del cliente, desplegables, hover y activo de la barra lateral y de las listas |
| `--pg-hundido` | blanco | lo que va dentro de una superficie: campos, hilo del simulador, tarjetas dentro de una columna del tablero, filas dentro de una tarjeta |

Regla de traducción: fondo de página → `fondo`; tarjeta o panel → `superficie`; lo de dentro →
`hundido`. Blanco sobre blanco se separa con borde Línea de 1 px, nunca con sombra.

**Siempre en claro:** no hay modo oscuro. `models/ir_http.py` y `static/src/js/color_scheme.js` ignoran el modo del navegador y el del usuario. El CSS oscuro de Odoo sigue compilando (lo vigila `tests/test_assets.py`), pero no se usa.

**Estados** (fondo / texto): ok `--pg-ok-bg`/`--pg-ok` (confirmado, libre) · pago
`--pg-pay-bg`/`--pg-pay` (esperando pago, avisos) · te necesita `--pg-need-bg`/`--pg-need`
(requiere a una persona, completa, errores) · neutro Arena / Tinta.

## Tipografía

Nunito servida en local (`static/fonts`, OFL). Pesos: **400** texto · **600** etiquetas ·
**700** botones · **800** títulos. Sin mayúsculas sostenidas.

| Uso | Tamaño | Clase |
|---|---|---|
| Lema / titular de login | 44 / 800 / -0.02em | `.pg-display` |
| Título de página | 32 / 800 / -0.01em | `.pg-title` |
| Título de sección | 24 / 800 | `.pg-h3` |
| Subtítulo | 17 / 800 | `.pg-h4` |
| Texto | 15 / 1.5 | `.pg-text` |
| Nota, meta | 13 / Piedra | `.pg-meta` |
| Antetítulo («Hola, Lucía») | 15 / Piedra | `.pg-eyebrow` |

Mixins SCSS: `pg-heading` (títulos) y `pg-meta` (notas).

## Forma y espacio

- Radios: **12** botones, campos y fotos · **14** filas y tarjetas interiores · **16**
  tarjetas · **20** paneles · **10** navegación · **999** chips (`--pg-r-*`).
- Espaciado en múltiplos de 4: 4 · 8 · 12 · 16 · 24 · 32 · 48.
- Bordes de 1 px en Línea; nunca líneas gruesas.
- **Sin sombras** dentro de la interfaz: la profundidad es Papel sobre blanco (ver «Fondos»).

### Huecos, campos y foco (reglas que Odoo rompe si no se cuidan)

- **Elementos repetidos siempre separados** (tarjetas de tablero, filas, burbujas): mínimo
  **8 px**. Odoo separa muchas piezas solo con su borde de 1 px (margen −1 px); si se quita el
  borde hay que poner el hueco. Tablero: `.o_kanban_record` lleva `margin-bottom: 8px` en
  columnas y `--Kanban-gap: 8px` sin agrupar (`backend.scss`).
- **Campos con caja y aire interior**: borde 1 px Línea, radio 12, fondo blanco en el
  backoffice y en el portal y relleno de al menos **6 × 12 px** (14 × 16 en el portal).
  Nunca texto pegado al borde ni el subrayado de Odoo con radio. Las fichas lo tienen en
  `backend.scss` (`.o_form_view .o_field_widget .o_input`); un campo nuevo fuera de una ficha
  usa `.form-control`.
- **Foco sin vino**: al escribir, solo el borde del campo pasa a **Tinta**. Nada de
  `outline`, halo (`box-shadow`) ni borde vino en campos, buscador o compositor de mensajes:
  Odoo pinta varios a la vez y se solapan. El vino de foco queda para botones y enlaces
  (`:focus-visible`, teclado). Variable global: `$input-focus-border-color` (Tinta) en
  `primary_variables.scss`.
- **Un solo vino por pantalla** también en componentes de Odoo: el botón «Enviar» del
  compositor va en Tinta, porque la acción principal es «Enviar mensaje».
- Al heredar un componente de Odoo, revisa en `vendor/odoo` sus estados `:hover`, `:focus`,
  `:focus-within` y `:has(:focus)`: suelen usar `$o-action`/`$primary` (vino).

## Imagen

Solo fotos reales de los cuadros, a color, en vertical **3:4** y con radio 12
(`.pg-photo`). Acompañan al contenido; nunca llevan texto encima.

## Componentes (`components.scss`)

| Clase | Qué es |
|---|---|
| `.btn.btn-primary` | Acción principal Vino (una por pantalla) |
| `.btn.pg-btn-dark` | Secundario Tinta («Ver pedido», «Enviar») |
| `.btn.pg-btn-ghost` / `.btn-secondary` | Con borde (en Odoo `btn-secondary` es el neutro) |
| `.btn.pg-btn-text` | Botón de texto en Piedra |
| `.pg-btn-lg` | Botón grande del portal (13 × 22) |
| `.pg-chip.pg-chip-ok/-pay/-need/-neutral` | Etiqueta de estado (`.pg-chip-sm` para 12 px) |
| `.pg-toggle` (+ `.active`) | Chip seleccionable: filtros, pestañas, opciones |
| `.pg-check` (+ `.is-on`) | Chip casilla sí/no: sin marcar blanco con borde Línea y «+»; marcado Tinta con «✓». El estado se lee por el signo, no solo por el color (Asistente · «Te pasa la conversación cuando…») |
| `.pg-loading` | Aviso «Cargando…» del backoffice: sello girando en tarjeta Papel r20 en el centro, sin sombra ni velo (quieto con `prefers-reduced-motion`). Sustituye al «Loading» de Odoo |
| `.pg-switch` (+ `.is-on`) | Interruptor 46×28: encendido Tinta, apagado Arena; bolita blanca. En un `<button>` vacío con `aria-label`; foco de teclado con contorno Tinta separado 2 px |
| `.pg-card` · `.pg-panel` · `.pg-box` | Tarjeta Papel r16 · panel Papel r20 · caja Papel r14 (filas dentro, en blanco) |
| `.pg-row` (+ `.pg-row-main/-title/-meta/-action`) | Fila de lista Papel r14 |
| `.pg-avatar` | Inicial en círculo Arena |
| `.pg-photo` (`.pg-photo-empty`) | Foto 3:4 del cuadro |
| `.pg-stepper` > `.pg-step.pg-step-done/-current/-todo` | Pasos en barras de 6 px |
| `.pg-kpi` (+ `-label/-value/-note`) | Cifra destacada |
| `.pg-lines` (+ `.pg-lines-total`) | Desglose de importes |
| `.pg-bubble` (`.pg-bubble-out`) | Burbuja de conversación. Va dentro de `.pg-bubble-row` (`.is-assistant` a la derecha) con `.pg-bubble-meta` debajo. Entre burbujas, ≥ 8 px |
| `.pg-bubble-photos` | Fotos que manda el cliente, dentro de su `.pg-bubble`, debajo del texto: miniaturas de 160 px de alto, radio 12, borde Línea, 8 px entre ellas; cada una enlaza a la foto entera |
| `.pg-sim` (`.pg-sim-head`, `.pg-sim-composer`) | Panel «Pruébalo» del simulador: título, chips y compositor en fila |
| `.pg-typing` (`.pg-typing-dots`) | «Escribiendo…» del asistente: va dentro de `.pg-bubble`; tres puntos que laten (quietos con `prefers-reduced-motion`) |
| `.pg-notice` | Aviso ocre (reserva, pago pendiente) |
| `.pg-pay` (+ `.pg-pay-total`, `.pg-pay-notice`) | Pago del pedido (3b · Pago): importe en 32/800, aviso de reserva en `.pg-notice` y el formulario de tarjeta de Odoo con el botón Vino a todo el ancho |

Ejemplos (QWeb y OWL usan las mismas clases):

```xml
<span class="pg-chip pg-chip-pay">Esperando pago</span>

<ol class="pg-stepper">
    <li class="pg-step pg-step-done">Pagado</li>
    <li class="pg-step pg-step-current" aria-current="step">Confirmado</li>
    <li class="pg-step pg-step-todo">En el taller</li>
</ol>

<a class="pg-row" href="/my/orders/1">
    <span class="pg-avatar">A</span>
    <span class="pg-row-main">
        <span class="pg-row-title">Ana Beltrán</span>
        <span class="pg-row-meta">No ha podido pagar · hace 1 h</span>
    </span>
    <span class="pg-row-action">Abrir</span>
</a>
```

## Backoffice

- Barra lateral propia (`static/src/webclient/sidebar`): sello + «pegote», menús de la app
  actual (los de Odoo, con sus permisos), «Aplicaciones» si hay más de una y el usuario con su
  rol al pie. Los roles los registra cada módulo en `pegote_brand.sidebar_roles` (`pegote_art`
  pone «Administrador» a cualquier usuario interno: Pegote no tiene roles propios).
- El contenido va en un panel blanco r16 con borde Línea; la barra superior de Odoo se queda con el systray.
- Barra superior (`static/src/js/systray.js`): solo **Actividades** y el **menú de usuario** (y
  depuración, que Odoo solo pone en modo desarrollador). Fuera el chat interno de Odoo, el nombre
  de la empresa, el anuncio de Studio y el estado de presencia («En línea»). Iconos en Tinta,
  contador como en la barra lateral (número 12/800 en Vino, sin círculo), avatar redondo sin punto
  de presencia y desplegables en panel Papel r16 con borde Línea, sin sombra.
- **Estados vacíos**: lista o tablero sin registros → sello de Pegote a 96 px (sin recolorear),
  título 24/800 Tinta y ayuda 15 Piedra. Las vistas siguen usando `o_view_nocontent_smiling_face`
  (también `_neutral_face` y `_empty_folder`); el sello lo pone `backend.scss`.
- Las pantallas nuevas (Inicio, Conversaciones, Semanas, Presupuesto, Asistente) se construyen
  con los componentes de arriba siguiendo su pantalla de la sección 3c.
- Si la maqueta choca con una función de Odoo, se conserva la función y se adapta con CSS
  (ejemplo: la barra de etapas sigue siendo la de Odoo, pintada como pasos).

## Correo y PDF

- **Correo:** fondo blanco, cuerpo Papel r20, sello 40 px, botón Vino r12, pie «pegote · tu
  hobby, en lienzo.» / «Escríbenos en Instagram: @pegote.art». Estilos en línea con los
  valores de los tokens; Nunito con Arial de respaldo.
- **Correo de pedido confirmado** (3b · Correo, `pegote_art.mail_template_order_confirmed`):
  «Pedido S000…» en Piedra, saludo y título en 30/800, texto de la semana y tabla de líneas con
  filas de 1 px en Línea y el total en 800. Los textos salen de `sale.order._get_pegote_mail_values()`;
  el botón del pedido lo pone la maqueta de correo de `pegote_brand`.
- **Formulario de tarjeta (Stripe):** va en un iframe y no le llega el CSS. Se le pasa el aspecto
  con la Appearance API desde los tokens `--pg-*` (`pegote_art/static/src/js/stripe_appearance.js`):
  campos blancos (`--pg-hundido`) con borde Línea y radio 12, foco solo con borde Tinta, error en `--pg-need`.
  Sin Link de Stripe. Nunito solo con https (Stripe no carga fuentes por http): en local se ve la
  fuente de sistema.
- **PDF:** `external_layout_pegote` + `report.scss`: sello 56 px, datos de empresa en Piedra,
  tablas con filas de 1 px en Línea, caja de cliente y total en Papel.
- **Ficha de producción** (no está en la maqueta; mismo PDF): resumen del encargo en cajas
  Papel y una tarjeta por monigote (radio 16, borde Línea). Clases `.pg-prod-*` en `report.scss`.

## Mapa maqueta → código

| Maqueta | Ficheros |
|---|---|
| 3a Marca | `tokens.scss`, `primary_variables.scss`, `components.scss` |
| 3b Login (solo del equipo, en `/equipo`: «Entra al taller») | `views/web_templates.xml` (`login_layout`), `frontend.scss`, `controllers/home.py`. El cliente no tiene cuenta (decisión del 2026-12-10): no se usa el login de clientes ni «Mis pedidos» de la maqueta |
| 3b Pedido (se abre con el enlace del pedido, con token) | `pegote_art/views/portal_templates.xml`, `frontend.scss` |
| 3b Pago | `pegote_art/views/portal_templates.xml` (`portal_payment`, dentro de la página del pedido en «Pendiente de pago»; sin el modal de Odoo), `.pg-pay` en `components.scss`. El desglose es la tabla de líneas del pedido; el formulario de tarjeta es el de Stripe |
| 3b Correo | `views/mail_templates.xml` (maqueta común); confirmación del pedido: `pegote_art/data/mail_template_data.xml` |
| 3b Factura PDF | `views/report_templates.xml`, `report.scss` |
| Ficha de producción (no está en la maqueta) | `pegote_art/report/production_sheet_templates.xml`, `report.scss` (`.pg-prod-*`) |
| 3c Backoffice | `static/src/webclient/sidebar/*`, `backend.scss`, `pegote_art/views/*.xml` |
| 3c Semanas | `pegote_art/views/pegote_semana_views.xml`: lista «S52 · 21 – 27 dic» + «5 de 6» + chip; ficha con `.pg-kpi` (Confirmados · Sin pagar · Libres), capacidad y «Bloquear semana». La lista y el detalle van en pantallas separadas (vistas de Odoo), no lado a lado |
| 3c Catálogo (precios) | `pegote_art/views/product_views.xml` (Catálogo → Precios) y `pegote_art/wizards/` (Catálogo → Taller) |
| 3c Asistente | `pegote_art/views/pegote_conversacion_views.xml`, `static/src/scss/simulator.scss`: «Pruébalo» a la derecha; tono y firma a la izquierda. «Asistente activo» y «Te pasa la conversación cuando…» quedan para P3.9. El conocimiento no está en la maqueta: se abre con Conocimiento y usa el formulario del catálogo (`pegote_prompt_views.xml`) |
| 3c Conversaciones | `pegote_art/views/pegote_conversacion_views.xml` (formulario bandeja), `static/src/scss/inbox.scss`: lista «Te necesitan» / «Todas», hilo y ficha del pedido. «Enviar» en Tinta. «Enviar nuevo enlace de pago» es el cobro (H2). El número del menú no se pinta: la barra no lleva cifras; el filtro las agrupa. Entre filas, 8 px |

## Pendiente

- Fotos originales de los cuadros en alta resolución (las temáticas aún no tienen foto).
- Logo del sello en vectorial o en mayor resolución (ahora 320 × 320).
