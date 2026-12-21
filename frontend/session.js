import {instalarNavegacion} from './navigation.js';

const fetchOriginal = window.fetch.bind(window);

async function cargarSesion() {
    const respuesta = await fetchOriginal('/auth/me', {cache: 'no-store', credentials: 'same-origin'});
    if (respuesta.status === 401) {
        location.replace('/login');
        throw new Error('Iniciá sesión para continuar.');
    }
    if (!respuesta.ok) throw new Error('No se pudo cargar tu sesión. Recargá la página.');
    return respuesta.json();
}

export const sesion = await cargarSesion();
export function puedeEditar(seccion) {return sesion.permisos[seccion] === 'editar';}

export async function apiFetch(url, opciones = {}) {
    const headers = new Headers(opciones.headers);
    const metodo = (opciones.method || 'GET').toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].includes(metodo)) {
        headers.set('X-CSRF-Token', sesion.csrf_token);
        headers.set('Content-Type', 'application/json');
    }
    if (sesion.boda_actual) headers.set('X-Wedding-ID', String(sesion.boda_actual.id));
    const respuesta = await fetchOriginal(url, {...opciones, headers, credentials: 'same-origin', cache: 'no-store'});
    if (respuesta.status === 401) location.replace('/login');
    return respuesta;
}

export function primeraSeccion() {
    return Object.entries(sesion.secciones).find(([id]) => sesion.permisos[id] !== 'sin_acceso')?.[1].ruta || '/cuenta';
}

function nodo(tag, texto, clase) {
    const e = document.createElement(tag);
    if (texto) e.textContent = texto;
    if (clase) e.className = clase;
    return e;
}

const seccion = document.body.dataset.seccion;
if (seccion && (!sesion.boda_actual || sesion.permisos[seccion] === 'sin_acceso')) {
    location.replace('/cuenta');
    throw new Error('Elegí una boda y una sección disponible.');
}

const sidebar = document.querySelector('.sidebar');
if (sidebar) {
    const nav = sidebar.querySelector('nav');
    for (const enlace of nav.querySelectorAll('a')) {
        const destino = enlace.getAttribute('href');
        const id = destino === '#' ? 'invitados' : Object.entries(sesion.secciones).find(([, s]) => s.ruta === destino)?.[0];
        if (id && (!sesion.boda_actual || sesion.permisos[id] === 'sin_acceso')) enlace.hidden = true;
    }
    const cuenta = nodo('a', 'Mi boda y accesos');
    cuenta.href = '/cuenta';
    if (location.pathname === '/cuenta') cuenta.className = 'activo';
    nav.append(cuenta);
    const perfil = nodo('div', null, 'session-perfil');
    perfil.append(nodo('strong', sesion.usuario.nombre), nodo('small', sesion.usuario.email));
    const salir = nodo('button', 'Cerrar sesión', 'session-salir');
    salir.type = 'button';
    salir.addEventListener('click', async () => {
        salir.disabled = true;
        try {
            const r = await apiFetch('/auth/logout', {method: 'POST'});
            if (!r.ok) throw new Error('No se pudo cerrar la sesión. Volvé a intentar.');
            location.replace('/login');
        } catch (e) {salir.disabled = false; alert(e.message);}
    });
    perfil.append(salir);
    sidebar.append(perfil);
    instalarNavegacion(sidebar, sesion);
}
if (seccion && sesion.boda_actual) {
    const banda = nodo('div', null, 'session-boda');
    banda.append(nodo('strong', sesion.boda_actual.nombre), nodo('span', puedeEditar(seccion) ? 'Podés editar esta sección' : 'Solo lectura'));
    document.querySelector('main').prepend(banda);
    document.body.dataset.lectura = String(!puedeEditar(seccion));
}
