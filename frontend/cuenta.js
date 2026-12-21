import {apiFetch, sesion, primeraSeccion} from './session.js';
const $ = id => document.getElementById(id);
const niveles = [['sin_acceso','Sin acceso'], ['ver','Solo ver'], ['editar','Ver y editar']];
let ocupado = false;
function nodo(tag, texto, clase) {
    const e = document.createElement(tag);
    if (texto) e.textContent = texto;
    if (clase) e.className = clase;
    return e;
}
async function peticion(url, metodo='GET', datos) {
    const r = await apiFetch(url, {method:metodo, ...(datos === undefined ? {} : {body:JSON.stringify(datos)})});
    const d = await r.json();
    if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Revisá los datos ingresados.');
    return d;
}
async function ejecutar(accion) {
    if (ocupado) return;
    ocupado = true;
    $('cuenta-error').textContent = '';
    document.querySelectorAll('.cuenta-main button').forEach(b => b.disabled = true);
    try {await accion();}
    catch (e) {$('cuenta-error').textContent = e instanceof TypeError ? 'No se pudo conectar con el servidor.' : e.message;}
    finally {ocupado = false; document.querySelectorAll('.cuenta-main button').forEach(b => b.disabled = false);}
}
function crearPermisos(contenedor, prefijo, permisos={}) {
    for (const [id, seccion] of Object.entries(sesion.secciones)) {
        const etiqueta = nodo('label', seccion.nombre);
        etiqueta.htmlFor = prefijo + '-' + id;
        const selector = nodo('select');
        selector.id = prefijo + '-' + id;
        selector.name = id;
        selector.append(...niveles.map(([v,t]) => new Option(t,v)));
        selector.value = permisos[id] || 'sin_acceso';
        const grupo = nodo('div'); grupo.append(etiqueta,selector); contenedor.append(grupo);
    }
}
function leerPermisos(contenedor) {
    return Object.fromEntries([...contenedor.querySelectorAll('select')].map(s => [s.name,s.value]));
}
function boton(texto, accion) {
    const b = nodo('button', texto, 'session-salir'); b.type = 'button'; b.addEventListener('click', () => ejecutar(accion)); return b;
}
$('cuenta-saludo').textContent = `Hola, ${sesion.usuario.nombre}. Elegí la boda que querés organizar.`;
if (sesion.verificacion_requerida && !sesion.usuario.email_verificado) {
    $('verificacion-pendiente').hidden=false;
    $('correo-pendiente').textContent=sesion.usuario.email;
    $('cuenta-organizacion').hidden=true;
}
$('reenviar-verificacion').addEventListener('click',()=>ejecutar(async()=>{
    const r=await peticion('/auth/verificacion/reenviar','POST',{});
    $('estado-verificacion').textContent=r.mensaje;
}));
$('reserva-boda').hidden = !sesion.tiene_boda_reservada;
for (const boda of sesion.bodas) {
    const card = nodo('article', null, 'cuenta-boda');
    card.append(nodo('strong', boda.nombre), nodo('span', boda.rol === 'pareja' ? 'Integrante de la pareja' : 'Wedding planner'));
    if (sesion.boda_actual?.id === boda.id) {
        const enlace = nodo('a', 'Abrir boda', 'boton-agregar'); enlace.href = primeraSeccion();
        if (primeraSeccion() === '/cuenta') card.append(nodo('small','Todavía no tenés secciones habilitadas. Pediles acceso a los novios.'));
        else card.append(enlace);
        card.append(nodo('small','Boda seleccionada'));
    } else card.append(boton('Seleccionar boda', async () => {await peticion(`/bodas/${boda.id}/seleccionar`,'POST'); location.reload();}));
    $('mis-bodas').append(card);
}
if (!sesion.bodas.length) $('mis-bodas').append(nodo('p','Todavía no tenés una boda vinculada. Podés crear una o unirte con un código.'));
$('form-crear-boda').addEventListener('submit', e => {e.preventDefault(); ejecutar(async () => {
    await peticion('/bodas','POST',{nombre:$('boda-nombre').value}); location.reload();
});});
$('form-unirse').addEventListener('submit', e => {e.preventDefault(); ejecutar(async () => {
    await peticion('/bodas/unirse','POST',{codigo:$('boda-codigo').value.trim()}); location.reload();
});});
crearPermisos($('opciones-permisos'),'invitar');
$('invitacion-rol').addEventListener('change', () => {$('permisos-invitacion').hidden = $('invitacion-rol').value !== 'planner';});
$('form-invitar').addEventListener('submit', e => {e.preventDefault(); ejecutar(async () => {
    const r = await peticion('/accesos/invitaciones','POST',{email:$('invitacion-email').value,rol:$('invitacion-rol').value,permisos:leerPermisos($('opciones-permisos'))});
    $('codigo-creado').hidden = false; $('invitacion-codigo').value = r.codigo; $('estado-copia').textContent = '';
    await cargarAccesos();
});});
$('copiar-codigo').addEventListener('click', async () => {
    try {await navigator.clipboard.writeText($('invitacion-codigo').value); $('estado-copia').textContent = 'Código copiado.';}
    catch (_) {$('invitacion-codigo').select(); $('estado-copia').textContent = 'Seleccioná y copiá el código.';}
});
async function cargarAccesos() {
    const datos = await peticion('/accesos');
    $('lista-miembros').replaceChildren();
    for (const miembro of datos.miembros) {
        const fila = nodo('article',null,'cuenta-miembro');
        fila.append(nodo('strong',miembro.nombre || miembro.email),nodo('p',miembro.email),nodo('small',miembro.rol === 'pareja' ? 'Pareja · acceso completo' : 'Wedding planner'));
        if (miembro.rol === 'planner') {
            const form = nodo('form',null,'cuenta-form');
            const opciones = nodo('div',null,'cuenta-permisos');
            crearPermisos(opciones,'miembro-'+miembro.id,miembro.permisos);
            const guardar = nodo('button','Guardar permisos','boton-agregar');
            form.append(opciones,guardar);
            form.addEventListener('submit', e => {e.preventDefault(); ejecutar(async () => {await peticion(`/accesos/miembros/${miembro.id}/permisos`,'PUT',leerPermisos(opciones)); await cargarAccesos();});});
            fila.append(form,boton('Quitar acceso',async () => {
                if (!confirm(`¿Quitar el acceso de ${miembro.nombre || miembro.email} a esta boda?`)) return;
                await peticion(`/accesos/miembros/${miembro.id}`,'DELETE'); await cargarAccesos();
            }));
        }
        $('lista-miembros').append(fila);
    }
    $('lista-invitaciones').replaceChildren();
    for (const inv of datos.invitaciones) {
        const fila = nodo('article',null,'cuenta-invitacion');
        const estado = inv.usada_en ? 'Aceptada' : inv.revocada_en ? 'Revocada' : Date.parse(inv.vence_en) <= Date.now() ? 'Vencida' : 'Pendiente';
        fila.append(nodo('strong',inv.email_destino),nodo('p',`${inv.rol === 'pareja' ? 'Pareja' : 'Wedding planner'} · ${estado}`));
        if (estado === 'Pendiente') fila.append(boton('Revocar código',async () => {await peticion(`/accesos/invitaciones/${inv.id}`,'DELETE'); await cargarAccesos();}));
        $('lista-invitaciones').append(fila);
    }
    if (!datos.invitaciones.length) $('lista-invitaciones').append(nodo('p','Todavía no generaste invitaciones.'));
}
if (sesion.boda_actual?.rol === 'pareja') {
    $('administrar-accesos').hidden = false;
    await ejecutar(cargarAccesos);
}
