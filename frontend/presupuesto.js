import {apiFetch as fetch, puedeEditar, sesion} from './session.js';
import {resumirGastos, distribuirRueda, dinero} from './presupuesto-core.js?v=3-proveedores';

const $ = id => document.getElementById(id);
const cargos = {todos: 'Todos los gastos', novio: 'A cargo del novio', novia: 'A cargo de la novia', compartido: 'Gastos compartidos'};
const nombresCargo = {novio: 'Novio', novia: 'Novia', compartido: 'Compartido'};
let datos = null;
let filtroCargo = 'todos';
let gastoEnEdicion = null;
let cargando = false;

function elemento(tag, texto, clase) {
    const nodo = document.createElement(tag);
    if (texto !== undefined) nodo.textContent = texto;
    if (clase) nodo.className = clase;
    return nodo;
}

async function peticion(url, metodo = 'GET', cuerpo) {
    const opciones = {method: metodo, cache: 'no-store'};
    if (cuerpo !== undefined) {
        opciones.headers = {'Content-Type': 'application/json'};
        opciones.body = JSON.stringify(cuerpo);
    }
    const respuesta = await fetch(url, opciones);
    let contenido;
    try { contenido = await respuesta.json(); } catch (_) {}
    if (!respuesta.ok) {
        let mensaje = 'No se pudo completar la operación. Volvé a intentarlo.';
        if (typeof contenido?.detail === 'string') mensaje = contenido.detail;
        else if (Array.isArray(contenido?.detail)) {
            const campos = {nombre: 'Nombre', importe: 'Importe', total: 'Presupuesto total', usd_ars: 'Cotización del dólar', eur_ars: 'Cotización del euro', fecha: 'Fecha', categoria: 'Categoría', cargo: 'Responsable', moneda: 'Moneda', estado: 'Estado'};
            mensaje = [...new Set(contenido.detail.map(error => {
                const campo = error.loc?.at(-1);
                return `Revisá ${campos[campo] || 'los datos ingresados'}: el valor no es válido.`;
            }))].join(' ');
        }
        throw new Error(mensaje);
    }
    return contenido;
}

function mostrarError(mensaje) {
    $('pres-error').textContent = mensaje;
    $('pres-error').hidden = !mensaje;
}

async function cargar() {
    if (cargando) return;
    cargando = true;
    $('reintentar').hidden = true;
    try {
        datos = await peticion('/presupuesto');
        mostrarError('');
        $('gasto-categoria').replaceChildren(...datos.categorias.map(cat => new Option(cat.nombre, cat.id)));
        renderizar();
        $('abrir-configuracion').disabled = false;
        $('agregar-gasto').disabled = false;
    } catch (error) {
        mostrarError('No se pudo actualizar el presupuesto. ' + error.message);
        $('reintentar').hidden = false;
    } finally {
        cargando = false;
    }
}

function renderizar() {
    const resumen = resumirGastos(datos.gastos, filtroCargo);
    const total = datos.configuracion.total_centavos;
    $('resumen-total').textContent = dinero(total);
    $('resumen-pagado').textContent = dinero(resumen.pagado);
    $('resumen-pendiente').textContent = dinero(resumen.pendiente);
    $('centro-etiqueta').textContent = filtroCargo === 'todos' ? 'PRESUPUESTO USADO' : `USADO · ${nombresCargo[filtroCargo].toUpperCase()}`;
    $('centro-usado').textContent = dinero(resumen.usado);
    $('centro-total').textContent = total > 0 ? `de ${dinero(total)} en total` : 'Presupuesto total sin definir';
    $('centro-porcentaje').textContent = total > 0 ? `${new Intl.NumberFormat('es-AR', {maximumFractionDigits: 1}).format(resumen.usado / total * 100)} % del total` : '';
    const excedido = total > 0 && resumen.usado > total;
    $('centro-porcentaje').classList.toggle('pres-over', excedido);
    $('vista-titulo').textContent = cargos[filtroCargo];
    $('rueda-aviso').classList.toggle('pres-over', excedido);
    $('rueda-aviso').textContent = excedido
        ? `Los gastos de esta vista superan el presupuesto por ${dinero(resumen.usado - total)}.`
        : total === 0 ? 'Configurá el presupuesto total para ver cuánto llevan usado.'
        : resumen.gastos.length ? 'Incluye gastos pagados y pendientes. Cada color representa una categoría.'
        : 'Todavía no hay gastos en esta vista. Agregá el primero para empezar.';

    const segmentos = distribuirRueda(resumen.categorias, resumen.usado, total);
    $('rueda-segmentos').replaceChildren();
    $('pres-leyenda').replaceChildren();
    for (const segmento of segmentos) {
        const categoria = datos.categorias.find(cat => cat.id === segmento.categoria);
        const circulo = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        const atributos = {cx: 200, cy: 200, r: 158, fill: 'none', stroke: categoria.color,
            'stroke-width': 40, pathLength: 100, transform: 'rotate(-90 200 200)',
            'stroke-dasharray': `${segmento.porcentaje} ${Math.max(0, 100 - segmento.porcentaje)}`,
            'stroke-dashoffset': -segmento.inicio};
        Object.entries(atributos).forEach(([clave, valor]) => circulo.setAttribute(clave, valor));
        const titulo = document.createElementNS('http://www.w3.org/2000/svg', 'title');
        titulo.textContent = `${categoria.nombre}: ${dinero(segmento.importe)}`;
        circulo.append(titulo);
        $('rueda-segmentos').append(circulo);
        agregarLeyenda(categoria.nombre, categoria.color, segmento.importe);
    }
    if (total > resumen.usado) agregarLeyenda('Resto del total', '#eeeae3', total - resumen.usado);
    if (!segmentos.length && total === 0) $('pres-leyenda').append(elemento('li', 'Los gastos aparecerán acá.', 'pres-small'));
    $('rueda-descripcion').textContent = `${cargos[filtroCargo]}. ${dinero(resumen.usado)} usados de ${dinero(total)}. ` +
        segmentos.map(s => `${datos.categorias.find(c => c.id === s.categoria).nombre}: ${dinero(s.importe)}`).join('. ');
    $('gastos-cantidad').textContent = `${resumen.gastos.length} ${resumen.gastos.length === 1 ? 'gasto' : 'gastos'} · ${cargos[filtroCargo].toLowerCase()}`;
    $('cotizaciones-resumen').textContent = ['USD', 'EUR'].map(moneda => {
        const tasa = datos.configuracion[`${moneda.toLowerCase()}_ars`];
        return tasa ? `1 ${moneda} = ${Number(tasa).toLocaleString('es-AR', {maximumFractionDigits: 6})} ARS` : `${moneda}: sin cotización`;
    }).join(' · ');
    renderizarTabla(resumen.gastos);
}

function agregarLeyenda(nombre, color, importe) {
    const fila = elemento('li');
    const punto = elemento('span', '', 'pres-dot');
    punto.style.backgroundColor = color;
    punto.setAttribute('aria-hidden', 'true');
    fila.append(punto, elemento('span', nombre, 'pres-category-name'), elemento('strong', dinero(importe)));
    $('pres-leyenda').append(fila);
}

function agregarAccionesGasto(grupo, gasto) {
        if (gasto.proveedor_id && sesion.permisos.proveedores !== 'sin_acceso') {
            const enlace = elemento('a', 'Ver proveedor', 'pres-button');
            enlace.href = `/proveedores/vista?proveedor=${gasto.proveedor_id}`;
            enlace.title = 'Gestionar el precio y los pagos desde la ficha del proveedor';
            grupo.append(enlace);
        }
        for (const [accion, texto] of gasto.proveedor_id || !puedeEditar('presupuesto') ? [] : [['estado', gasto.estado === 'pagado' ? 'Volver a pendiente' : 'Marcar pagado'], ['editar', 'Editar'], ['eliminar', 'Eliminar']]) {
            const boton = elemento('button', texto);
            boton.type = 'button'; boton.dataset.accion = accion; boton.dataset.id = gasto.id;
            boton.setAttribute('aria-label', `${texto}: ${gasto.nombre}`);
            grupo.append(boton);
        }
}

function renderizarTabla(gastos) {
    $('tabla-gastos').replaceChildren();
    $('tarjetas-gastos').replaceChildren();
    const individual = filtroCargo === 'novio' || filtroCargo === 'novia';
    $('importe-pesos-titulo').textContent = individual ? `Parte ${filtroCargo === 'novio' ? 'del novio' : 'de la novia'} (ARS)` : 'En pesos';
    for (const gasto of gastos) {
        const fila = elemento('tr');
        const nombre = elemento('td');
        nombre.append(elemento('span', gasto.nombre, 'pres-gasto-nombre'));
        if (gasto.descripcion) nombre.append(elemento('span', gasto.descripcion, 'pres-gasto-nota'));
        const notas = [gasto.proveedor];
        if (gasto.fecha) notas.push(gasto.fecha.split('-').reverse().join('/'));
        if (notas.filter(Boolean).length) nombre.append(elemento('span', notas.filter(Boolean).join(' · '), 'pres-gasto-nota'));
        const categoria = datos.categorias.find(cat => cat.id === gasto.categoria);
        const celdaCategoria = elemento('td');
        const punto = elemento('span', '', 'pres-dot'); punto.style.backgroundColor = categoria.color;
        celdaCategoria.append(punto, document.createTextNode(' ' + categoria.nombre));
        const celdaEstado = elemento('td');
        celdaEstado.append(elemento('span', gasto.estado === 'pagado' ? 'Pagado' : 'Pendiente', `pres-badge ${gasto.estado}`));
        const acciones = elemento('td');
        const grupo = elemento('div', undefined, 'pres-row-actions');
        agregarAccionesGasto(grupo, gasto);
        acciones.append(grupo);
        const cargoVisible = gasto.cargo === 'compartido' && individual ? 'Compartido · 50 %' : nombresCargo[gasto.cargo];
        fila.append(nombre, celdaCategoria, elemento('td', cargoVisible),
            elemento('td', dinero(gasto.importe_centavos, gasto.moneda, true), 'pres-amount'),
            elemento('td', dinero(gasto.importe_vista_centavos), 'pres-amount'), celdaEstado, acciones);
        $('tabla-gastos').append(fila);
        const tarjeta = elemento('article', undefined, 'pres-gasto-card');
        tarjeta.append(elemento('h3', gasto.nombre));
        if (gasto.descripcion) tarjeta.append(elemento('p', gasto.descripcion));
        if (notas.filter(Boolean).length) tarjeta.append(elemento('p', notas.filter(Boolean).join(' · ')));
        const detalles = elemento('dl');
        for (const [etiqueta, valor] of [
            ['Categoría', categoria.nombre], ['A cargo de', cargoVisible],
            ['Importe original', dinero(gasto.importe_centavos, gasto.moneda, true)],
            [individual ? 'Su parte (ARS)' : 'En pesos', dinero(gasto.importe_vista_centavos)]
        ]) detalles.append(elemento('dt', etiqueta), elemento('dd', valor));
        const estado = elemento('span', gasto.estado === 'pagado' ? 'Pagado' : 'Pendiente', `pres-badge ${gasto.estado}`);
        const controles = elemento('div', undefined, 'pres-row-actions');
        agregarAccionesGasto(controles, gasto);
        tarjeta.append(detalles, estado, controles);
        $('tarjetas-gastos').append(tarjeta);

    }
    if (!gastos.length) {
        $('tarjetas-gastos').append(elemento('p', 'No hay gastos en esta vista.', 'pres-empty'));
        const fila = elemento('tr');
        const celda = elemento('td', 'No hay gastos en esta vista. Usá “Agregar gasto” para cargar uno.', 'pres-empty');
        celda.colSpan = 7; fila.append(celda); $('tabla-gastos').append(fila);
    }
}

function abrirGasto(gasto = null) {
    gastoEnEdicion = gasto?.id ?? null;
    $('form-gasto').reset();
    $('error-gasto').textContent = '';
    $('titulo-gasto').textContent = gasto ? 'Editar gasto' : 'Agregar gasto';
    if (gasto) {
        for (const campo of ['nombre', 'descripcion', 'proveedor', 'categoria', 'moneda', 'cargo', 'estado', 'fecha']) {
            $(`gasto-${campo}`).value = gasto[campo] ?? '';
        }
        $('gasto-importe').value = (gasto.importe_centavos / 100).toFixed(2);
    } else if (filtroCargo !== 'todos') {
        $('gasto-cargo').value = filtroCargo;
    }
    mostrarCotizacionGasto();
    $('dialog-gasto').showModal();
    $('gasto-nombre').focus();
}

function mostrarCotizacionGasto() {
    const moneda = $('gasto-moneda').value;
    const tasa = datos.configuracion[`${moneda.toLowerCase()}_ars`];
    $('gasto-cotizacion').textContent = moneda === 'ARS' ? '' : tasa
        ? `Se convertirá a pesos con 1 ${moneda} = ${Number(tasa).toLocaleString('es-AR', {maximumFractionDigits: 6})} ARS.`
        : `Primero definí la cotización de ${moneda} en “Configurar presupuesto”.`;
}

async function guardarFormulario(dialogo, errorId, operacion) {
    if (dialogo.dataset.guardando === 'si') return;
    dialogo.dataset.guardando = 'si';
    const botones = [...dialogo.querySelectorAll('button')];
    botones.forEach(boton => boton.disabled = true);
    $(errorId).textContent = '';
    try {
        await operacion();
        dialogo.close();
        await cargar();
    } catch (error) {
        $(errorId).textContent = error.message;
    } finally {
        delete dialogo.dataset.guardando;
        botones.forEach(boton => boton.disabled = false);
    }
}

$('filtros-cargo').addEventListener('click', evento => {
    const boton = evento.target.closest('button[data-cargo]');
    if (!boton || !datos) return;
    filtroCargo = boton.dataset.cargo;
    $('filtros-cargo').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === boton)));
    renderizar();
});
$('agregar-gasto').addEventListener('click', () => abrirGasto());
$('reintentar').addEventListener('click', cargar);
$('gasto-moneda').addEventListener('change', mostrarCotizacionGasto);
$('abrir-configuracion').addEventListener('click', () => {
    $('config-total').value = (datos.configuracion.total_centavos / 100).toFixed(2);
    $('config-usd').value = datos.configuracion.usd_ars ?? '';
    $('config-eur').value = datos.configuracion.eur_ars ?? '';
    $('error-configuracion').textContent = '';
    $('dialog-configuracion').showModal();
    $('config-total').focus();
});
document.querySelectorAll('dialog').forEach(dialogo => {
    dialogo.addEventListener('cancel', evento => {if (dialogo.dataset.guardando === 'si') evento.preventDefault();});
    dialogo.querySelector('[data-cerrar]').addEventListener('click', () => dialogo.close());
});
$('form-configuracion').addEventListener('submit', evento => {
    evento.preventDefault();
    const cuerpo = {total: $('config-total').value, usd_ars: $('config-usd').value || null, eur_ars: $('config-eur').value || null};
    guardarFormulario($('dialog-configuracion'), 'error-configuracion', () => peticion('/presupuesto/configuracion', 'PUT', cuerpo));
});
$('form-gasto').addEventListener('submit', evento => {
    evento.preventDefault();
    const cuerpo = {};
    for (const campo of ['nombre', 'descripcion', 'proveedor', 'categoria', 'importe', 'moneda', 'cargo', 'estado']) {
        cuerpo[campo] = $(`gasto-${campo}`).value.trim();
    }
    cuerpo.fecha = $('gasto-fecha').value || null;
    const url = gastoEnEdicion === null ? '/presupuesto/gastos' : `/presupuesto/gastos/${gastoEnEdicion}`;
    guardarFormulario($('dialog-gasto'), 'error-gasto', () => peticion(url, gastoEnEdicion === null ? 'POST' : 'PUT', cuerpo));
});
async function accionarGasto(evento) {
    const boton = evento.target.closest('button[data-accion]');
    if (!boton || boton.disabled) return;
    const gasto = datos.gastos.find(g => g.id === Number(boton.dataset.id));
    if (!gasto) return;
    if (boton.dataset.accion === 'editar') {abrirGasto(gasto); return;}
    if (boton.dataset.accion === 'eliminar' && !confirm(`¿Eliminar el gasto “${gasto.nombre}”?`)) return;
    const botones = [...boton.closest('tr, article').querySelectorAll('button')];
    botones.forEach(b => b.disabled = true);
    try {
        if (boton.dataset.accion === 'eliminar') await peticion(`/presupuesto/gastos/${gasto.id}`, 'DELETE');
        else await peticion(`/presupuesto/gastos/${gasto.id}/estado`, 'PATCH', {estado: gasto.estado === 'pagado' ? 'pendiente' : 'pagado'});
        await cargar();
    } catch (error) {mostrarError(error.message);}
    finally {botones.forEach(b => b.disabled = false);}
}
$('tabla-gastos').addEventListener('click', accionarGasto);
$('tarjetas-gastos').addEventListener('click', accionarGasto);

cargar();
