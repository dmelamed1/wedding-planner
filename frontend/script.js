import {apiFetch as fetch, puedeEditar} from './session.js';
import {seleccionarInvitados, nombreParte} from './invitados-core.js?v=1';

const $ = id => document.getElementById(id);
const estados = [
    ['pendiente', 'Pendiente'], ['invitacion_enviada', 'Invitación enviada'],
    ['confirmado', 'Confirmado'], ['rechazado', 'Rechazado']
];
const modal = $('modal-invitado');
const formulario = $('form-invitado');
let todosLosInvitados = [];
let invitadoEnEdicion = null;
let ocupado = false;
let cargado = false;

function nodo(tag, texto, clase) {
    const elemento = document.createElement(tag);
    if (texto !== undefined) elemento.textContent = texto;
    if (clase) elemento.className = clase;
    return elemento;
}

async function peticion(url, opciones = {}) {
    const respuesta = await fetch(url, opciones);
    const datos = await respuesta.json();
    if (!respuesta.ok) throw new Error(typeof datos.detail === 'string' ? datos.detail : 'Revisá los datos ingresados.');
    return datos;
}

function mostrarError(error) {
    $('error-lista-invitados').textContent = error instanceof TypeError ? 'No se pudo conectar con el servidor. Volvé a intentar.' : error.message;
    $('error-lista-invitados').hidden = false;
}

function actualizarResumen() {
    $('total-invitados').textContent = todosLosInvitados.length;
    $('total-confirmados').textContent = todosLosInvitados.filter(i => i.estado === 'confirmado').length;
    $('total-pendientes').textContent = todosLosInvitados.filter(i => i.estado === 'pendiente').length;
}

async function cargarInvitados() {
    $('vista-invitados').setAttribute('aria-busy', 'true');
    $('reintentar-invitados').disabled = true;
    try {
        todosLosInvitados = await peticion('/invitados');
        cargado = true;
        $('error-lista-invitados').hidden = true;
        $('reintentar-invitados').hidden = true;
        actualizarResumen();
        filtrarInvitados();
    } catch (error) {
        mostrarError(error);
        $('reintentar-invitados').hidden = false;
        if (!cargado) {
            $('resultados-invitados').textContent = 'No se pudieron cargar los invitados.';
            $('tabla-invitados').replaceChildren();
            $('tarjetas-invitados').replaceChildren();
        }
    } finally {
        $('vista-invitados').setAttribute('aria-busy', 'false');
        $('reintentar-invitados').disabled = false;
    }
}

function bloquearEdicion(valor) {
    ocupado = valor;
    $('abrir-formulario').disabled = valor;
    document.querySelectorAll('#vista-invitados button, #vista-invitados .selector-estado').forEach(control => {
        control.disabled = valor || !puedeEditar('invitados');
    });
}

function crearEstado(invitado, vista) {
    const selector = nodo('select', undefined, 'selector-estado ' + invitado.estado);
    selector.id = `estado-${vista}-${invitado.id}`;
    selector.setAttribute('aria-label', `Estado de ${invitado.nombre} ${invitado.apellido}`);
    selector.append(...estados.map(([valor, texto]) => new Option(texto, valor)));
    selector.value = invitado.estado;
    selector.disabled = ocupado || !puedeEditar('invitados');
    selector.addEventListener('change', async () => {
        if (ocupado || !puedeEditar('invitados')) return;
        const estado = selector.value;
        bloquearEdicion(true);
        try {
            await peticion(`/invitados/${invitado.id}`, {method: 'PATCH', body: JSON.stringify({estado})});
            invitado.estado = estado;
            actualizarResumen(); filtrarInvitados();
            await cargarInvitados();
        } catch (error) {
            mostrarError(error);
            selector.value = invitado.estado;
        } finally {bloquearEdicion(false);}
    });
    return selector;
}

function crearAcciones(invitado) {
    const acciones = nodo('div', undefined, 'invitados-tarjeta-acciones');
    if (!puedeEditar('invitados')) return acciones;
    const editar = nodo('button', 'Editar', 'boton-editar');
    editar.type = 'button'; editar.dataset.accion = 'editar'; editar.dataset.id = invitado.id;
    editar.setAttribute('aria-label', `Editar a ${invitado.nombre} ${invitado.apellido}`);
    editar.disabled = ocupado;
    editar.addEventListener('click', () => abrirFormulario(invitado));
    const eliminar = nodo('button', 'Eliminar', 'boton-eliminar');
    eliminar.type = 'button'; eliminar.dataset.accion = 'eliminar'; eliminar.dataset.id = invitado.id;
    eliminar.setAttribute('aria-label', `Eliminar a ${invitado.nombre} ${invitado.apellido}`);
    eliminar.disabled = ocupado;
    eliminar.addEventListener('click', async () => {
        if (ocupado || !confirm(`¿Seguro que querés eliminar a ${invitado.nombre} ${invitado.apellido}?`)) return;
        bloquearEdicion(true);
        try {
            await peticion(`/invitados/${invitado.id}`, {method: 'DELETE'});
            todosLosInvitados = todosLosInvitados.filter(i => i.id !== invitado.id);
            actualizarResumen(); filtrarInvitados();
            await cargarInvitados();
        } catch (error) {mostrarError(error);}
        finally {bloquearEdicion(false);}
    });
    acciones.append(editar, eliminar);
    return acciones;
}

function mostrarInvitados(invitados) {
    const tabla = $('tabla-invitados');
    const tarjetas = $('tarjetas-invitados');
    tabla.replaceChildren(); tarjetas.replaceChildren();
    if (!invitados.length) {
        const mensaje = todosLosInvitados.length ? 'No encontramos invitados que coincidan con la búsqueda y los filtros.' : 'Todavía no hay invitados en esta boda.';
        const fila = nodo('tr'); const celda = nodo('td', mensaje, 'sin-resultados');
        celda.colSpan = 6; fila.append(celda); tabla.append(fila);
        tarjetas.append(nodo('p', mensaje, 'invitados-vacio'));
        return;
    }
    for (const invitado of invitados) {
        const fila = nodo('tr'); fila.dataset.id = invitado.id;
        fila.append(nodo('td', invitado.nombre), nodo('td', invitado.apellido));
        const estado = nodo('td'); estado.append(crearEstado(invitado, 'tabla')); fila.append(estado);
        fila.append(nodo('td', invitado.telefono || '—'), nodo('td', nombreParte(invitado.de_parte_de)));
        const acciones = nodo('td'); acciones.append(crearAcciones(invitado)); fila.append(acciones);
        tabla.append(fila);

        const tarjeta = nodo('article', undefined, 'invitados-tarjeta');
        tarjeta.setAttribute('role', 'listitem'); tarjeta.dataset.id = invitado.id;
        tarjeta.append(nodo('h3', `${invitado.nombre} ${invitado.apellido}`),
            nodo('span', `De parte de: ${nombreParte(invitado.de_parte_de)}`, 'invitados-parte'),
            nodo('p', invitado.telefono ? `Teléfono: ${invitado.telefono}` : 'Sin teléfono cargado', 'invitados-telefono'));
        const etiqueta = nodo('label', 'Estado'); etiqueta.htmlFor = `estado-tarjeta-${invitado.id}`;
        tarjeta.append(etiqueta, crearEstado(invitado, 'tarjeta'));
        if (puedeEditar('invitados')) tarjeta.append(crearAcciones(invitado));
        tarjetas.append(tarjeta);
    }
}

function filtrarInvitados() {
    if (!cargado) return;
    const estado = $('filtrar-estado').value;
    const filtrados = seleccionarInvitados(todosLosInvitados, {
        texto: $('buscar-invitado').value, deParteDe: $('filtrar-parte').value
    }).filter(i => estado === 'todos' || i.estado === estado);
    $('resultados-invitados').textContent = `${filtrados.length} de ${todosLosInvitados.length} ${todosLosInvitados.length === 1 ? 'invitado' : 'invitados'}`;
    mostrarInvitados(filtrados);
}

function abrirFormulario(invitado = null) {
    if (ocupado || !puedeEditar('invitados')) return;
    formulario.reset();
    invitadoEnEdicion = invitado?.id ?? null;
    $('titulo-formulario').textContent = invitado ? 'Editar invitado' : 'Agregar invitado';
    $('guardar-invitado').textContent = invitado ? 'Guardar cambios' : 'Guardar invitado';
    for (const [id, campo] of [['nombre','nombre'],['apellido','apellido'],['telefono','telefono'],['restriccion','restriccion_alimentaria']]) {
        $(id).value = invitado?.[campo] ?? '';
    }
    $('de-parte-de').value = invitado?.de_parte_de || 'sin_definir';
    $('estado').value = invitado?.estado || 'pendiente';
    $('error-formulario').textContent = '';
    document.body.classList.add('invitados-form-abierto');
    modal.showModal();
}

function cerrarFormulario() {if (!ocupado) modal.close();}
$('abrir-formulario').addEventListener('click', () => abrirFormulario());
$('cancelar').addEventListener('click', cerrarFormulario);
$('cerrar-formulario').addEventListener('click', cerrarFormulario);
modal.addEventListener('cancel', evento => {if (ocupado) evento.preventDefault();});
modal.addEventListener('close', () => {
    document.body.classList.remove('invitados-form-abierto');
    invitadoEnEdicion = null;
    formulario.reset();
});

formulario.addEventListener('submit', async evento => {
    evento.preventDefault();
    if (ocupado || !puedeEditar('invitados')) return;
    const datos = {nombre: $('nombre').value.trim(), apellido: $('apellido').value.trim(),
        telefono: $('telefono').value.trim() || null, de_parte_de: $('de-parte-de').value,
        restriccion_alimentaria: $('restriccion').value.trim() || null};
    if (!datos.nombre || !datos.apellido) {
        $('error-formulario').textContent = 'Ingresá el nombre y el apellido.';
        return;
    }
    const estado = $('estado').value;
    const id = invitadoEnEdicion;
    let datosGuardados = false;
    bloquearEdicion(true);
    formulario.setAttribute('aria-busy', 'true');
    modal.querySelectorAll('input,select,button').forEach(c => c.disabled = true);
    $('guardar-invitado').textContent = 'Guardando…';
    $('error-formulario').textContent = '';
    try {
        if (id !== null) {
            await peticion(`/invitados/${id}/datos`, {method: 'PATCH', body: JSON.stringify(datos)});
            const anterior = todosLosInvitados.find(i => i.id === id);
            Object.assign(anterior, datos);
            datosGuardados = true;
            if (estado !== anterior.estado) {
                await peticion(`/invitados/${id}`, {method: 'PATCH', body: JSON.stringify({estado})});
                anterior.estado = estado;
            }
        } else {
            const nuevo = await peticion('/invitados', {method: 'POST', body: JSON.stringify({...datos, estado})});
            todosLosInvitados.push(nuevo.invitado);
        }
        actualizarResumen(); filtrarInvitados();
        modal.close();
        $('abrir-formulario').disabled = false;
        $('abrir-formulario').focus();
        await cargarInvitados();
    } catch (error) {
        $('error-formulario').textContent = (datosGuardados ? 'Los datos se guardaron, pero no se pudo cambiar el estado. ' : '') +
            (error instanceof TypeError ? 'No se pudo conectar con el servidor. Volvé a intentar.' : error.message);
        if (datosGuardados) {actualizarResumen(); filtrarInvitados();}
    } finally {
        bloquearEdicion(false);
        formulario.setAttribute('aria-busy', 'false');
        modal.querySelectorAll('input,select,button').forEach(c => c.disabled = false);
        $('guardar-invitado').textContent = invitadoEnEdicion !== null ? 'Guardar cambios' : 'Guardar invitado';
    }
});

$('buscar-invitado').addEventListener('input', filtrarInvitados);
$('filtrar-estado').addEventListener('change', filtrarInvitados);
$('filtrar-parte').addEventListener('change', filtrarInvitados);
$('reintentar-invitados').addEventListener('click', cargarInvitados);
cargarInvitados();
