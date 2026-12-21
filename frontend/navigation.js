// Menú compartido. Recibe los enlaces que session.js ya filtró por permisos.
export function instalarNavegacion(sidebar, sesion) {
    const nav = sidebar.querySelector('nav');
    const titulo = sidebar.querySelector('h2');
    const perfil = sidebar.querySelector('.session-perfil');
    const principal = document.querySelector('main');
    if (!nav || !titulo || !perfil || !principal) return;

    const compacto = window.matchMedia('(max-width: 900px)');
    const crear = (tag, clase, texto) => {
        const elemento = document.createElement(tag);
        elemento.className = clase;
        if (texto) elemento.textContent = texto;
        return elemento;
    };
    const encabezado = crear('div', 'nav-encabezado');
    const marca = crear('div', 'nav-marca');
    const boda = crear('span', 'nav-boda-actual', sesion.boda_actual?.nombre || 'Mi cuenta');
    boda.title = boda.textContent;
    marca.append(titulo, boda);

    const boton = crear('button', 'nav-toggle');
    boton.type = 'button';
    const icono = crear('span', 'nav-icono');
    icono.setAttribute('aria-hidden', 'true');
    boton.append(icono, crear('span', '', 'Menú'));
    boton.setAttribute('aria-expanded', 'false');
    boton.setAttribute('aria-controls', 'panel-navegacion');
    encabezado.append(marca, boton);

    const panel = crear('div', 'nav-panel');
    panel.id = 'panel-navegacion';
    nav.setAttribute('aria-label', 'Navegación principal');
    for (const enlace of nav.querySelectorAll('a')) {
        if (enlace.getAttribute('href') === '#') enlace.href = '/';
        if (new URL(enlace.href, location.href).pathname === location.pathname) {
            enlace.setAttribute('aria-current', 'page');
        }
    }
    panel.append(nav, perfil);
    sidebar.prepend(encabezado);
    sidebar.append(panel);
    sidebar.dataset.menuAbierto = 'false';

    principal.id ||= 'contenido-principal';
    principal.tabIndex = -1;
    const salto = crear('a', 'saltar-contenido', 'Saltar al contenido');
    salto.href = '#' + principal.id;
    document.body.prepend(salto);

    function cerrar(devolverFoco = false) {
        sidebar.dataset.menuAbierto = 'false';
        boton.setAttribute('aria-expanded', 'false');
        if (devolverFoco) boton.focus();
    }
    boton.addEventListener('click', () => {
        const abierto = sidebar.dataset.menuAbierto !== 'true';
        sidebar.dataset.menuAbierto = String(abierto);
        boton.setAttribute('aria-expanded', String(abierto));
    });
    document.addEventListener('keydown', evento => {
        if (evento.key === 'Escape' && compacto.matches && sidebar.dataset.menuAbierto === 'true') {
            cerrar(true);
        }
    });
    document.addEventListener('pointerdown', evento => {
        if (compacto.matches && !sidebar.contains(evento.target)) cerrar();
    });
    sidebar.addEventListener('focusout', evento => {
        if (compacto.matches && evento.relatedTarget && !sidebar.contains(evento.relatedTarget)) cerrar();
    });
    nav.addEventListener('click', evento => {
        if (compacto.matches && evento.target.closest('a')) cerrar();
    });
    compacto.addEventListener('change', () => {
        const teniaFoco = panel.contains(document.activeElement);
        const focoEnBoton = document.activeElement === boton;
        cerrar(compacto.matches && teniaFoco);
        if (!compacto.matches && focoEnBoton) {
            nav.querySelector('a[aria-current=page]:not([hidden]), a:not([hidden])')?.focus();
        }
    });
    const ajustarAltura = () => {
        if (compacto.matches) {
            document.documentElement.style.setProperty('--altura-cabecera', `${Math.ceil(sidebar.getBoundingClientRect().height)}px`);
        }
    };
    new ResizeObserver(ajustarAltura).observe(sidebar);
    ajustarAltura();
}
