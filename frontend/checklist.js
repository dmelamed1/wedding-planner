import {apiFetch as fetch, puedeEditar} from './session.js';
const $ = id => document.getElementById(id);
const responsables = {novio: 'Novio', novia: 'Novia', ambos: 'Ambos'};
let tareas = null;
let filtroActual = 'todos';
let tareaEnEdicion = null;
let ocupado = false;

async function peticion(url, metodo = 'GET', cuerpo) {
    const opciones = {method: metodo, cache: 'no-store'};
    if (cuerpo !== undefined) {
        opciones.headers = {'Content-Type': 'application/json'};
        opciones.body = JSON.stringify(cuerpo);
    }
    const respuesta = await fetch(url, opciones);
    const datos = await respuesta.json();
    if (!respuesta.ok) {
        throw new Error(typeof datos.detail === 'string' ? datos.detail : 'Revisá el nombre de la tarea y su responsable.');
    }
    return datos;
}

function actualizarControles() {
    document.querySelectorAll('.checklist-main button, .checklist-main input, .checklist-main select')
        .forEach(control => control.disabled = ocupado || (!puedeEditar('checklist') && control.matches('input[type=checkbox]')));
    $('lista-tareas').setAttribute('aria-busy', String(ocupado));
}

async function ejecutar(accion, errorId = 'error-lista') {
    if (ocupado) return false;
    ocupado = true;
    actualizarControles();
    $(errorId).textContent = '';
    try {
        await accion();
        return true;
    } catch (error) {
        $(errorId).textContent = error.message || 'No se pudo completar la operación.';
        $('reintentar-tareas').hidden = false;
        if (tareas === null) $('resumen-tareas').textContent = 'No se pudieron cargar las tareas.';
        return false;
    } finally {
        ocupado = false;
        actualizarControles();
    }
}

async function refrescar(filtro = filtroActual) {
    const nuevasTareas = await peticion(`/checklist?responsable=${filtro}`);
    tareas = nuevasTareas;
    filtroActual = filtro;
    $('error-lista').textContent = '';
    $('reintentar-tareas').hidden = true;
    $('filtros-tareas').querySelectorAll('button').forEach(boton => {
        boton.setAttribute('aria-pressed', String(boton.dataset.responsable === filtro));
    });
    $('titulo-lista').textContent = filtro === 'todos' ? 'Todas las tareas' : `Tareas ${filtro === 'novio' ? 'del novio' : 'de la novia'}`;
    renderizar();
}

function renderizar() {
    $('lista-tareas').replaceChildren();
    const hechas = tareas.filter(tarea => tarea.completada).length;
    $('resumen-tareas').textContent = `${hechas} de ${tareas.length} tareas completadas`;
    $('progreso-tareas').max = tareas.length || 1;
    $('progreso-tareas').value = hechas;
    for (const tarea of tareas) {
        const fila = document.createElement('li');
        fila.className = `checklist-fila${tarea.completada ? ' hecha' : ''}`;
        const etiqueta = document.createElement('label');
        etiqueta.className = 'checklist-tarea';
        const casilla = document.createElement('input');
        casilla.type = 'checkbox';
        casilla.disabled = !puedeEditar('checklist');
        casilla.checked = tarea.completada;
        casilla.dataset.id = tarea.id;
        const titulo = document.createElement('span');
        titulo.className = 'checklist-texto';
        titulo.textContent = tarea.titulo;
        etiqueta.append(casilla, titulo);
        const responsable = document.createElement('span');
        responsable.className = 'checklist-responsable';
        responsable.textContent = responsables[tarea.responsable];
        const acciones = document.createElement('div');
        acciones.className = 'checklist-acciones';
        for (const [accion, texto] of [['editar', 'Editar'], ['eliminar', 'Eliminar']]) {
            const boton = document.createElement('button');
            boton.type = 'button';
            boton.dataset.accion = accion;
            boton.dataset.id = tarea.id;
            boton.textContent = texto;
            boton.setAttribute('aria-label', `${texto}: ${tarea.titulo}`);
            acciones.append(boton);
        }
        fila.append(etiqueta, responsable, acciones);
        $('lista-tareas').append(fila);
    }
    if (!tareas.length) {
        const vacio = document.createElement('li');
        vacio.className = 'checklist-vacia';
        vacio.textContent = 'Todavía no hay tareas en esta lista. Agregá la primera arriba.';
        $('lista-tareas').append(vacio);
    }
}

function restablecerFormulario() {
    tareaEnEdicion = null;
    $('form-tarea').reset();
    $('tarea-responsable').value = filtroActual === 'todos' ? 'ambos' : filtroActual;
    $('titulo-formulario').textContent = 'Agregar tarea';
    $('guardar-tarea').textContent = '+ Agregar tarea';
    $('cancelar-edicion').hidden = true;
    $('error-formulario').textContent = '';
}

$('form-tarea').addEventListener('submit', evento => {
    evento.preventDefault();
    const cuerpo = {titulo: $('tarea-titulo').value.trim(), responsable: $('tarea-responsable').value};
    if (!cuerpo.titulo) {$('error-formulario').textContent = 'Escribí el nombre de la tarea.'; return;}
    ejecutar(async () => {
        const editando = tareaEnEdicion !== null;
        await peticion(editando ? `/checklist/tareas/${tareaEnEdicion}` : '/checklist/tareas', editando ? 'PUT' : 'POST', cuerpo);
        restablecerFormulario();
        await refrescar();
    }, 'error-formulario');
});
$('cancelar-edicion').addEventListener('click', restablecerFormulario);
$('reintentar-tareas').addEventListener('click', () => ejecutar(() => refrescar()));
$('filtros-tareas').addEventListener('click', evento => {
    const boton = evento.target.closest('button[data-responsable]');
    if (!boton) return;
    ejecutar(() => refrescar(boton.dataset.responsable));
});
$('lista-tareas').addEventListener('change', async evento => {
    const casilla = evento.target.closest('input[type="checkbox"]');
    if (!casilla) return;
    const tarea = tareas.find(t => t.id === Number(casilla.dataset.id));
    if (!tarea) return;
    const completada = casilla.checked;
    const exito = await ejecutar(async () => {
        await peticion(`/checklist/tareas/${tarea.id}/estado`, 'PATCH', {completada});
        await refrescar();
    });
    if (!exito) casilla.checked = tarea.completada;
});
$('lista-tareas').addEventListener('click', evento => {
    const boton = evento.target.closest('button[data-accion]');
    if (!boton || ocupado) return;
    const tarea = tareas.find(t => t.id === Number(boton.dataset.id));
    if (!tarea) return;
    if (boton.dataset.accion === 'editar') {
        tareaEnEdicion = tarea.id;
        $('tarea-titulo').value = tarea.titulo;
        $('tarea-responsable').value = tarea.responsable;
        $('titulo-formulario').textContent = 'Editar tarea';
        $('guardar-tarea').textContent = 'Guardar cambios';
        $('cancelar-edicion').hidden = false;
        $('error-formulario').textContent = '';
        $('tarea-titulo').focus();
        return;
    }
    if (!confirm(`¿Eliminar la tarea “${tarea.titulo}”?`)) return;
    ejecutar(async () => {
        await peticion(`/checklist/tareas/${tarea.id}`, 'DELETE');
        if (tareaEnEdicion === tarea.id) restablecerFormulario();
        await refrescar();
    });
});

ejecutar(() => refrescar());
