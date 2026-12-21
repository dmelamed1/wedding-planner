import {apiFetch as fetch, puedeEditar} from './session.js';
import {dinero} from './presupuesto-core.js?v=2-compartidos';
import {filtrarProveedores} from './proveedores-core.js?v=1';

const $ = id => document.getElementById(id);
const cargos = {novio: 'Novio', novia: 'Novia', compartido: 'Compartido · 50/50'};
let datos = null, editandoId = null, pagosId = null, ocupado = false;

function nodo(tag, texto, clase) {
    const e = document.createElement(tag);
    if (texto !== undefined) e.textContent = texto;
    if (clase) e.className = clase;
    return e;
}
function proveedor(id) {return datos?.proveedores.find(p => p.id === id);}
function hoy() {return new Intl.DateTimeFormat('sv-SE', {timeZone: 'America/Buenos_Aires'}).format(new Date());}

async function peticion(url, metodo = 'GET', cuerpo) {
    const opciones = {method: metodo, cache: 'no-store'};
    if (cuerpo !== undefined) {opciones.headers = {'Content-Type': 'application/json'}; opciones.body = JSON.stringify(cuerpo);}
    const respuesta = await fetch(url, opciones);
    const data = await respuesta.json();
    if (!respuesta.ok) {
        const campos = {nombre: 'nombre', categoria: 'categoría', email: 'email', precio: 'precio total', importe: 'importe', fecha: 'fecha', moneda: 'moneda', contacto: 'contacto', telefono: 'teléfono', notas: 'notas', estado: 'estado', medio: 'medio de pago', nota: 'nota', cargo: 'responsable'};
        const mensaje = typeof data.detail === 'string' ? data.detail
            : Array.isArray(data.detail) ? [...new Set(data.detail.map(e => `Revisá ${campos[e.loc?.at(-1)] || 'los datos ingresados'}.`))].join(' ')
            : 'No se pudo completar la operación.';
        throw new Error(mensaje);
    }
    return data;
}

function actualizarBloqueo() {
    document.querySelectorAll('.proveedores-page main button, .proveedores-page main input, .proveedores-page main select, .proveedores-page dialog button, .proveedores-page dialog input, .proveedores-page dialog select, .proveedores-page dialog textarea')
        .forEach(e => e.disabled = ocupado || datos === null);
    $('proveedores-lista').setAttribute('aria-busy', String(ocupado));
    $('proveedor-moneda').disabled = ocupado || (proveedor(editandoId)?.pagado_centavos > 0);
    const p = proveedor(pagosId);
    const sinPagoPosible = !p || p.saldo_centavos === 0 || p.estado === 'descartado';
    $('form-pago').querySelectorAll('input, button').forEach(e => e.disabled = ocupado || sinPagoPosible);
}

async function ejecutar(accion, errorId = 'proveedores-error') {
    if (ocupado) return;
    ocupado = true;
    $(errorId).textContent = '';
    if (errorId === 'proveedores-error') $(errorId).hidden = true;
    actualizarBloqueo();
    try {await accion();}
    catch (error) {
        $(errorId).textContent = error instanceof TypeError ? 'No se pudo conectar con el servidor.' : error.message;
        $(errorId).hidden = false;
        $('proveedores-reintentar').hidden = false;
        if (!datos) $('prov-resultados').textContent = 'No se pudieron cargar los proveedores.';
    } finally {ocupado = false; actualizarBloqueo();}
}

async function cargar() {
    datos = await peticion('/proveedores');
    $('proveedores-error').hidden = true;
    $('proveedores-reintentar').hidden = true;
    for (const [id, opciones, primera] of [
        ['prov-filtrar-categoria', datos.categorias, 'Todas'], ['prov-filtrar-estado', datos.estados, 'Todos'],
        ['proveedor-categoria', datos.categorias, 'Seleccionar categoría'], ['proveedor-estado', datos.estados, null]
    ]) {
        const anterior = $(id).value;
        $(id).replaceChildren(...(primera ? [new Option(primera, id.startsWith('prov-filtrar') ? 'todos' : '')] : []), ...opciones.map(o => new Option(o.nombre, o.id)));
        if ([...$(id).options].some(o => o.value === anterior)) $(id).value = anterior;
    }
    renderizar();
    if ($('dialog-pagos').open) renderizarPagos();
}

function renderizar() {
    if (!datos) return;
    const visibles = filtrarProveedores(datos.proveedores, {
        texto: $('prov-buscar').value, categoria: $('prov-filtrar-categoria').value,
        estado: $('prov-filtrar-estado').value, pago: $('prov-filtrar-pago').value, moneda: $('prov-filtrar-moneda').value
    });
    $('prov-total').textContent = visibles.length;
    $('prov-contratados').textContent = visibles.filter(p => ['contratado','finalizado'].includes(p.estado)).length;
    $('prov-pendientes').textContent = visibles.filter(p => p.saldo_centavos > 0 && ['contratado','finalizado'].includes(p.estado)).length;
    $('prov-resultados').textContent = `${visibles.length} ${visibles.length === 1 ? 'proveedor' : 'proveedores'} de ${datos.proveedores.length}`;
    $('proveedores-lista').replaceChildren();
    for (const p of visibles) {
        const card = nodo('article', undefined, 'prov-card');
        const heading = nodo('div', undefined, 'prov-card-heading');
        const nombre = nodo('div');
        nombre.append(nodo('h2', p.nombre), nodo('p', datos.categorias.find(c => c.id === p.categoria).nombre, 'prov-card-category'));
        heading.append(nombre, nodo('span', datos.estados.find(e => e.id === p.estado).nombre, `prov-status ${p.estado}`));
        const contacto = nodo('div', undefined, 'prov-contact');
        if (p.contacto) contacto.append(nodo('span', p.contacto));
        if (p.telefono) {const tel = nodo('a', p.telefono); tel.href = 'tel:' + p.telefono.replace(/[^+\d]/g, ''); contacto.append(tel);}
        if (p.email) {const email = nodo('a', p.email); email.href = 'mailto:' + p.email; contacto.append(email);}
        if (!contacto.children.length) contacto.append(nodo('span', 'Sin datos de contacto'));
        const importes = nodo('div', undefined, 'prov-money');
        for (const [etiqueta, centavos] of [['Precio total', p.precio_centavos], ['Pagado', p.pagado_centavos], ['Saldo', p.saldo_centavos]]) {
            const columna = nodo('div'); columna.append(nodo('span', etiqueta), nodo('strong', dinero(centavos, p.moneda, true))); importes.append(columna);
        }
        const progreso = nodo('progress'); progreso.max = p.precio_centavos || 1; progreso.value = p.pagado_centavos;
        progreso.setAttribute('aria-label', `Pagado a ${p.nombre}: ${dinero(p.pagado_centavos,p.moneda)} de ${dinero(p.precio_centavos,p.moneda)}`);
        const footer = nodo('div', undefined, 'prov-card-footer');
        const acciones = nodo('div', undefined, 'prov-actions');
        for (const [accion, texto] of [['pagos', 'Ver pagos'], ['editar','Editar'], ['eliminar','Eliminar']]) {
            const b = nodo('button', texto); b.type = 'button'; b.dataset.accion = accion; b.dataset.id = p.id;
            b.setAttribute('aria-label', `${texto}: ${p.nombre}`); b.disabled = ocupado; acciones.append(b);
        }
        footer.append(nodo('span', cargos[p.cargo]), acciones);
        card.append(heading, contacto, importes, progreso, footer);
        if (p.notas) card.append(nodo('p', p.notas, 'prov-notas'));
        $('proveedores-lista').append(card);
    }
    if (!visibles.length) $('proveedores-lista').append(nodo('p', datos.proveedores.length
        ? 'No hay proveedores que coincidan con la búsqueda y los filtros.' : 'Todavía no cargaron proveedores. Agregá el primero para empezar.', 'prov-empty'));
}

function abrirProveedor(p = null) {
    editandoId = p?.id ?? null;
    $('form-proveedor').reset();
    $('error-proveedor').textContent = '';
    $('titulo-proveedor').textContent = p ? 'Editar proveedor' : 'Agregar proveedor';
    if (p) {
        for (const campo of ['nombre','categoria','contacto','telefono','email','estado','moneda','cargo','notas']) $(`proveedor-${campo}`).value = p[campo];
        $('proveedor-precio').value = (p.precio_centavos / 100).toFixed(2);
    } else {$('proveedor-categoria').value = ''; $('proveedor-estado').value = 'por_contactar';}
    $('proveedor-moneda-nota').textContent = p?.pagado_centavos ? 'La moneda se conserva porque ya hay pagos registrados.' : 'Podés dejar el precio en 0 hasta recibir una cotización.';
    actualizarBloqueo();
    $('dialog-proveedor').showModal(); $('proveedor-nombre').focus();
}

function abrirPagos(p) {
    pagosId = p.id;
    $('form-pago').reset(); $('pago-fecha').value = hoy(); $('error-pago').textContent = '';
    renderizarPagos(); $('dialog-pagos').showModal(); actualizarBloqueo();
}

function renderizarPagos() {
    const p = proveedor(pagosId);
    if (!p) {$('dialog-pagos').close(); return;}
    $('titulo-pagos').textContent = p.nombre;
    $('pagos-resumen').textContent = `Precio: ${dinero(p.precio_centavos,p.moneda,true)} · Pagado: ${dinero(p.pagado_centavos,p.moneda,true)} · Saldo: ${dinero(p.saldo_centavos,p.moneda,true)}`;
    $('pago-importe-label').textContent = `Importe en ${p.moneda}`;
    $('pago-importe').max = (p.saldo_centavos / 100).toFixed(2);
    $('pagos-aviso').textContent = !puedeEditar('proveedores') ? 'Podés consultar los pagos. Para registrar cambios, pediles permiso de edición a los novios.'
        : p.estado === 'descartado' ? 'Este proveedor está descartado. Editá su estado para registrar nuevos pagos.'
        : !p.precio_centavos ? 'Definí el precio total desde Editar proveedor antes de registrar pagos.'
        : !p.saldo_centavos ? 'Este proveedor ya está pagado por completo.'
        : 'El primer pago marca al proveedor como Contratado. Cada pago actualiza automáticamente el saldo de Presupuesto.';
    $('pagos-lista').replaceChildren();
    for (const pago of p.pagos) {
        const fila = nodo('li'); const detalles = nodo('div');
        detalles.append(nodo('strong', dinero(pago.importe_centavos,p.moneda,true)), nodo('small', [pago.fecha.split('-').reverse().join('/'),pago.medio].filter(Boolean).join(' · ')));
        if (pago.nota) detalles.append(nodo('small',pago.nota));
        const b = nodo('button','Eliminar'); b.type = 'button'; b.dataset.pago = pago.id;
        b.dataset.edicion = '';
        b.setAttribute('aria-label', `Eliminar pago de ${dinero(pago.importe_centavos,p.moneda)} del ${pago.fecha}`);
        fila.append(detalles,b); $('pagos-lista').append(fila);
    }
    if (!p.pagos.length) $('pagos-lista').append(nodo('li','Todavía no hay pagos registrados.'));
}

$('nuevo-proveedor').addEventListener('click', () => abrirProveedor());
$('proveedores-reintentar').addEventListener('click', () => ejecutar(cargar));
$('prov-buscar').addEventListener('input', renderizar);
for (const id of ['prov-filtrar-categoria','prov-filtrar-estado','prov-filtrar-pago','prov-filtrar-moneda']) $(id).addEventListener('change', renderizar);
document.querySelectorAll('.proveedores-page dialog').forEach(d => {
    d.querySelector('[data-cerrar]').addEventListener('click', () => d.close());
    d.addEventListener('cancel', e => {if (ocupado) e.preventDefault();});
});
$('form-proveedor').addEventListener('submit', evento => {
    evento.preventDefault();
    const cuerpo = {};
    for (const campo of ['nombre','categoria','contacto','telefono','email','estado','precio','moneda','cargo','notas']) cuerpo[campo] = $(`proveedor-${campo}`).value.trim();
    ejecutar(async () => {
        await peticion(editandoId === null ? '/proveedores' : `/proveedores/${editandoId}`, editandoId === null ? 'POST' : 'PUT', cuerpo);
        $('dialog-proveedor').close(); await cargar();
    }, 'error-proveedor');
});
$('form-pago').addEventListener('submit', evento => {
    evento.preventDefault();
    const cuerpo = {}; for (const campo of ['importe','fecha','medio','nota']) cuerpo[campo] = $(`pago-${campo}`).value.trim();
    ejecutar(async () => {
        await peticion(`/proveedores/${pagosId}/pagos`, 'POST', cuerpo);
        $('form-pago').reset(); $('pago-fecha').value = hoy(); await cargar();
    }, 'error-pago');
});
$('editar-desde-pagos').addEventListener('click', () => {const p = proveedor(pagosId); $('dialog-pagos').close(); abrirProveedor(p);});
$('pagos-lista').addEventListener('click', evento => {
    const boton = evento.target.closest('button[data-pago]'); if (!boton || ocupado) return;
    const p = proveedor(pagosId), pago = p.pagos.find(p => p.id === Number(boton.dataset.pago));
    if (!pago || !confirm(`¿Eliminar el pago de ${dinero(pago.importe_centavos,p.moneda,true)}? Se actualizará también Presupuesto.`)) return;
    ejecutar(async () => {await peticion(`/proveedores/${pagosId}/pagos/${pago.id}`, 'DELETE'); await cargar();}, 'error-pago');
});
$('proveedores-lista').addEventListener('click', evento => {
    const boton = evento.target.closest('button[data-accion]'); if (!boton || ocupado) return;
    const p = proveedor(Number(boton.dataset.id)); if (!p) return;
    if (boton.dataset.accion === 'editar') {abrirProveedor(p); return;}
    if (boton.dataset.accion === 'pagos') {abrirPagos(p); return;}
    if (!confirm(`¿Eliminar a ${p.nombre}? Se eliminarán también sus pagos y los importes vinculados en Presupuesto.`)) return;
    ejecutar(async () => {await peticion(`/proveedores/${p.id}`, 'DELETE'); await cargar();});
});

ejecutar(async () => {
    await cargar();
    const id = Number(new URLSearchParams(location.search).get('proveedor'));
    if (proveedor(id)) abrirPagos(proveedor(id));
});
