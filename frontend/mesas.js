import {crearVistaSalon} from './salon-viewport.js';
import {apiFetch as fetch, puedeEditar} from './session.js';
import {seleccionarInvitados, nombreParte} from './invitados-core.js?v=1';

let todasLasMesas = [];
let todosLosInvitados = [];
let objetosSalon = [];
let mesaSeleccionadaId = null;
let objetoSeleccionadoId = null;
let mesaEnEdicionId = null;
let objetoEnEdicionId = null;
let pixelesPorMetro;
let busquedaInvitadoMesa = '';
let parteInvitadosMesa = 'todos';

const $ = id => document.getElementById(id);

const superficie = document.querySelector('.salon-plano-scroll');
const detalle = $('detalle-mesa'), lugarDetalle = detalle.parentElement;
const sheet = $('detalle-movil'), movil = matchMedia('(max-width: 900px)');
function abrirDetalle() {
    if (!movil.matches || sheet.open) return;
    $('detalle-movil-contenido').append(detalle);
    sheet.showModal();
}
sheet.addEventListener('close', () => {
    if (sheet.open) return;
    lugarDetalle.append(detalle);
    if (movil.matches) ($('ver-detalle').disabled ? $('seleccionar-elemento') : $('ver-detalle')).focus({preventScroll:true});
});
$('cerrar-detalle').addEventListener('click', () => sheet.close());
movil.addEventListener('change', () => {if (!movil.matches && sheet.open) {sheet.close(); lugarDetalle.append(detalle);}});
function seleccionarElemento(elemento) {
    mesaSeleccionadaId = elemento.dataset.elemento === 'mesa' ? Number(elemento.dataset.id) : null;
    objetoSeleccionadoId = elemento.dataset.elemento === 'objeto' ? Number(elemento.dataset.id) : null;
    dibujarPlano(); mostrarDetalle(); abrirDetalle();
}
const vista = crearVistaSalon({superficie, plano: $('plano-mesas'), editable: puedeEditar('mesas'),
    seleccionar: seleccionarElemento,
    informar: mensaje => $('estado-plano').textContent = mensaje,
    guardar: async (elemento, posicion) => {
        const tipo = elemento.dataset.elemento, id = Number(elemento.dataset.id);
        const lista = tipo === 'mesa' ? todasLasMesas : objetosSalon;
        await peticion(`/${tipo === 'mesa' ? 'mesas' : 'objetos-salon'}/${id}/posicion`, opcionesJSON('PATCH', posicion));
        Object.assign(lista.find(item => item.id === id), posicion);
    }
});
if (!puedeEditar('mesas')) $('ayuda-plano').textContent = 'Un toque muestra el detalle · Dos dedos acercan o alejan · Arrastrá para recorrer el plano.';
$('ver-detalle').addEventListener('click', abrirDetalle);
$('seleccionar-elemento').addEventListener('change', evento => {
    const [tipo,id] = evento.target.value.split(':');
    const elemento = $('plano-mesas').querySelector(`[data-elemento="${tipo}"][data-id="${Number(id)}"]`);
    if (elemento) {vista.centrar(elemento); seleccionarElemento(elemento);}
});
function prepararElemento(elemento, item, tipo) {
    elemento.dataset.elemento = tipo; elemento.dataset.id = item.id;
    elemento.tabIndex = 0; elemento.setAttribute('role','button');
    elemento.setAttribute('aria-label', `${item.nombre}: ver ${tipo === 'mesa' ? 'invitados' : 'detalle'}`);
}

async function peticion(url, opciones) {
    const respuesta = await fetch(url, opciones);
    if (!respuesta.ok) {
        let mensaje = `Error HTTP ${respuesta.status}`;
        try {
            const data = await respuesta.json();
            if (typeof data.detail === 'string') {
                mensaje = data.detail;
            } else if (Array.isArray(data.detail)) {
                const mensajes = data.detail.map(error => {
                    const campo = error.loc?.[error.loc.length - 1];
                    if (campo === 'ancho_m' || campo === 'largo_m') {
                        if (error.type === 'missing') return 'Recargá la página e ingresá el ancho y el largo en metros.';
                        return `${campo === 'ancho_m' ? 'El ancho' : 'El largo'} debe ser un número mayor a cero, en metros.`;
                    }
                    return error.msg || 'Revisá los datos ingresados.';
                });
                mensaje = [...new Set(mensajes)].join(' ');
            }
        } catch (_) {}
        throw new Error(mensaje);
    }
    return respuesta.json();
}

function opcionesJSON(method, data) {
    return {method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)};
}

async function cargarDatos() {
    try {
        const [mesas, invitados, objetos, configuracion] = await Promise.all([
            peticion('/mesas'), peticion('/mesas/invitados'), peticion('/objetos-salon'), peticion('/salon/config')
        ]);
        todasLasMesas = mesas;
        todosLosInvitados = invitados;
        objetosSalon = objetos;
        pixelesPorMetro = configuracion.pixeles_por_metro;
        $('plano-mesas').style.setProperty('--paso-cuadricula', `${pixelesPorMetro}px`);
        dibujarPlano();
        mostrarDetalle();
    } catch (error) { console.error(error); alert('No se pudo cargar el salón: '+error.message); }
}

function svgElemento(tipo, atributos) {
    const elemento = document.createElementNS('http://www.w3.org/2000/svg', tipo);
    Object.entries(atributos).forEach(([clave,valor])=>elemento.setAttribute(clave,valor));
    return elemento;
}

function dibujarPlano() {
    const plano = $('plano-mesas');
    plano.innerHTML = '';
    let anchoPlano = 1500, largoPlano = 1050;
    objetosSalon.forEach(objeto => {
        const girado = objeto.rotacion % 180 !== 0;
        anchoPlano = Math.max(anchoPlano, objeto.x + (girado ? objeto.largo_m : objeto.ancho_m) * pixelesPorMetro);
        largoPlano = Math.max(largoPlano, objeto.y + (girado ? objeto.ancho_m : objeto.largo_m) * pixelesPorMetro);
    });
    todasLasMesas.forEach(mesa => {
        anchoPlano = Math.max(anchoPlano, mesa.x + 120);
        largoPlano = Math.max(largoPlano, mesa.y + 120);
    });
    plano.style.width = `${anchoPlano}px`;
    plano.style.height = `${largoPlano}px`;
    objetosSalon.forEach(objeto => {
        const elemento = document.createElement('div');
        elemento.className = `objeto-salon tipo-${objeto.tipo}`;
        if (objeto.id === objetoSeleccionadoId) elemento.classList.add('seleccionada');
        const ancho = objeto.ancho_m * pixelesPorMetro;
        const largo = objeto.largo_m * pixelesPorMetro;
        const girado = objeto.rotacion % 180 !== 0;
        // El contenedor coincide con el área visible, también al arrastrar un objeto girado.
        Object.assign(elemento.style, {
            left: `${objeto.x}px`, top: `${objeto.y}px`,
            width: `${girado ? largo : ancho}px`, height: `${girado ? ancho : largo}px`
        });
        const cuerpo = document.createElement('div');
        cuerpo.className = 'objeto-salon-cuerpo';
        Object.assign(cuerpo.style, {
            width: `${ancho}px`, height: `${largo}px`,
            transform: `translate(-50%, -50%) rotate(${objeto.rotacion}deg)`
        });
        cuerpo.setAttribute('aria-hidden', 'true');
        const nombre = document.createElement('span');
        nombre.className = 'objeto-salon-nombre';
        nombre.textContent = objeto.nombre;
        elemento.title = objeto.nombre;
        elemento.append(cuerpo, nombre);
        prepararElemento(elemento,objeto,'objeto');
        plano.appendChild(elemento);

    });
    todasLasMesas.forEach(mesa => {
        const ocupados = todosLosInvitados.filter(i=>i.mesa_id===mesa.id).length;
        const contenedor = document.createElement('div');
        contenedor.className = 'mesa-visual';
        if (mesa.id===mesaSeleccionadaId) contenedor.classList.add('seleccionada');
        Object.assign(contenedor.style,{left:`${mesa.x}px`,top:`${mesa.y}px`});
        const svg = svgElemento('svg',{viewBox:'0 0 120 120'});
        const forma = mesa.forma==='redonda'
            ? svgElemento('circle',{cx:60,cy:60,r:32})
            : svgElemento('rect',{x:26,y:35,width:68,height:50,rx:8});
        Object.entries({fill:'#e9e5dc',stroke:'#66745e','stroke-width':1.7}).forEach(([k,v])=>forma.setAttribute(k,v));
        svg.appendChild(forma);
        const nombre = svgElemento('text',{x:60,y:57,'text-anchor':'middle','font-size':9,fill:'#485541'});
        const etiqueta = mesa.nombre.length>16?mesa.nombre.slice(0,15)+'…':mesa.nombre;
        nombre.textContent=etiqueta;
        svg.appendChild(nombre);
        const contador = svgElemento('text',{x:60,y:71,'text-anchor':'middle','font-size':9,fill:'#485541'});
        contador.textContent=`${ocupados}/${mesa.capacidad}`;
        svg.appendChild(contador);
        // Las sillas representan cantidades, no posiciones asignadas.
        for(let i=0;i<mesa.capacidad;i++){
            const angulo=-Math.PI/2+2*Math.PI*i/mesa.capacidad;
            const silla=svgElemento('circle',{cx:60+46*Math.cos(angulo),cy:60+46*Math.sin(angulo),r:5.8,fill:i<ocupados?'#8ba283':'#fff',stroke:'#66745e','stroke-width':1.2});
            svg.appendChild(silla);
        }
        contenedor.appendChild(svg);
        prepararElemento(contenedor,mesa,'mesa');
        plano.appendChild(contenedor);

    });
    const selector = $('seleccionar-elemento');
    selector.replaceChildren(new Option('Elegí un elemento',''));
    for (const [tipo,lista] of [['mesa',todasLasMesas],['objeto',objetosSalon]]) {
        for (const item of lista) selector.add(new Option(item.nombre, `${tipo}:${item.id}`));
    }
    selector.value = mesaSeleccionadaId !== null ? `mesa:${mesaSeleccionadaId}` : objetoSeleccionadoId !== null ? `objeto:${objetoSeleccionadoId}` : '';
    $('ver-detalle').disabled = !selector.value;
    vista.actualizar(anchoPlano,largoPlano);

}

function boton(texto,clase,accion) {
    const b=document.createElement('button');b.textContent=texto;b.className=clase;b.dataset.edicion='';b.addEventListener('click',accion);return b;
}
function parrafo(texto) {const p=document.createElement('p');p.textContent=texto;return p;}
function titulo(texto){const h=document.createElement('h2');h.textContent=texto;return h;}

function mostrarDetalle() {
    const detalle=$('detalle-mesa');detalle.innerHTML='';
    if(objetoSeleccionadoId!==null){
        const obj=objetosSalon.find(o=>o.id===objetoSeleccionadoId);
        if(!obj) return;
        detalle.append(titulo(obj.nombre),parrafo('Elemento del salón · Arrastralo para ubicarlo.'));
        const formatoMetros = new Intl.NumberFormat('es-AR', {maximumFractionDigits: 4});
        detalle.appendChild(parrafo(`${formatoMetros.format(obj.ancho_m)} × ${formatoMetros.format(obj.largo_m)} m · Giro: ${obj.rotacion}°`));
        detalle.appendChild(boton('Editar medidas', 'boton-secundario', () => abrirFormularioObjeto(obj)));
        const rotar = boton('', 'boton-icono-mesa boton-rotar-objeto', async () => {
            rotar.disabled = true;
            try {
                const resultado = await peticion(`/objetos-salon/${obj.id}/rotacion`, {method: 'PATCH'});
                obj.rotacion = resultado.rotacion;
                dibujarPlano();
                mostrarDetalle();
            } catch (error) {
                alert(error.message);
            } finally {
                rotar.disabled = false;
            }
        });
        rotar.title = 'Girar 90° a la derecha';
        rotar.setAttribute('aria-label', 'Girar objeto 90 grados a la derecha');
        rotar.innerHTML = `<svg viewBox="0 0 24 24" width="21" height="21" fill="none"
            stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M20 7v5h-5"/><path d="M20 12a8 8 0 1 0-2.3 5.7"/>
        </svg>`;
        detalle.appendChild(rotar);
        detalle.appendChild(boton('Eliminar objeto','boton-eliminar-mesa',async()=>{
            if(!confirm(`¿Eliminar ${obj.nombre}?`))return;
            try{await peticion(`/objetos-salon/${obj.id}`,{method:'DELETE'});objetoSeleccionadoId=null;await cargarDatos();}catch(e){alert(e.message);}
        }));
        return;
    }
    const mesa=todasLasMesas.find(m=>m.id===mesaSeleccionadaId);
    if(!mesa){detalle.append(titulo('Seleccioná una mesa'),parrafo('Hacé clic en una mesa para ver y gestionar sus invitados.'));return;}
    const asignados=todosLosInvitados.filter(i=>i.mesa_id===mesa.id);
    const disponibles=todosLosInvitados.filter(i=>i.mesa_id==null);
    detalle.append(titulo(mesa.nombre),parrafo(`${asignados.length} de ${mesa.capacidad} lugares ocupados`));
    const acciones=document.createElement('div');acciones.className='acciones-mesa';
    acciones.append(
        boton('Editar mesa','boton-editar-mesa',()=>abrirEdicionMesa(mesa)),
        boton('Eliminar mesa','boton-eliminar-mesa',()=>eliminarMesa(mesa))
    );
    detalle.appendChild(acciones);
    const filtros = document.createElement('div');
    filtros.className = 'filtros-invitados-mesa';
    const etiquetaBusqueda = document.createElement('label');
    etiquetaBusqueda.htmlFor = 'buscar-invitado-mesa';
    etiquetaBusqueda.textContent = 'Buscar invitado';
    const buscador = document.createElement('input');
    buscador.id = 'buscar-invitado-mesa';
    buscador.type = 'search';
    buscador.placeholder = 'Nombre o apellido…';
    buscador.value = busquedaInvitadoMesa;
    const etiquetaParte = document.createElement('label');
    etiquetaParte.htmlFor = 'filtrar-parte-mesa';
    etiquetaParte.textContent = 'De parte de';
    const filtroParte = document.createElement('select');
    filtroParte.id = 'filtrar-parte-mesa';
    for (const [valor, texto] of [['todos', 'Todos'], ['novio', 'Novio'], ['novia', 'Novia'], ['sin_definir', 'Sin definir']]) {
        filtroParte.add(new Option(texto, valor));
    }
    filtroParte.value = parteInvitadosMesa;
    filtros.append(etiquetaBusqueda, buscador, etiquetaParte, filtroParte);
    detalle.appendChild(filtros);
    const tituloAsignados = document.createElement('h3');
    tituloAsignados.className = 'titulo-invitados-mesa';
    tituloAsignados.textContent = 'En esta mesa';
    detalle.appendChild(tituloAsignados);
    const lista=document.createElement('div');lista.className='lista-invitados-mesa';
    const filasAsignadas = [];
    if(!asignados.length)lista.appendChild(parrafo('Todavía no hay invitados asignados.'));

    asignados.forEach(invitado => {
        const fila = document.createElement("div");
        fila.className = "invitado-mesa";
        filasAsignadas.push({invitado, fila});

        const nombre = document.createElement("span");
        nombre.textContent =
            `${invitado.nombre} ${invitado.apellido} · ${nombreParte(invitado.de_parte_de)}`;

        const accionesInv = document.createElement("div");
        accionesInv.className = "acciones-invitado-mesa";

        // Botón para mover de mesa
        const mover = document.createElement("button");
        mover.dataset.edicion = '';
        mover.className = "boton-icono-mesa";
        mover.title = "Mover a otra mesa";
        mover.setAttribute("aria-label", "Mover a otra mesa");

        mover.innerHTML = `
            <svg viewBox="0 0 24 24" width="19" height="19"
                fill="none" stroke="currentColor"
                stroke-width="1.8" stroke-linecap="round"
                stroke-linejoin="round">
                <path d="M15 14l5-5-5-5"/>
                <path d="M4 20v-7a4 4 0 0 1 4-4h12"/>
            </svg>
        `;

        // Botón para quitar de la mesa
        const quitar = document.createElement("button");
        quitar.dataset.edicion = '';
        quitar.className = "boton-icono-mesa boton-basura";
        quitar.title = "Quitar de la mesa";
        quitar.setAttribute("aria-label", "Quitar de la mesa");

        quitar.innerHTML = `
            <svg viewBox="0 0 24 24" width="19" height="19"
                fill="none" stroke="currentColor"
                stroke-width="1.8" stroke-linecap="round"
                stroke-linejoin="round">
                <path d="M3 6h18"/>
                <path d="M8 6V4h8v2"/>
                <path d="M5 6l1 15h12l1-15"/>
                <path d="M10 10v7"/>
                <path d="M14 10v7"/>
            </svg>
        `;

        quitar.addEventListener("click", () => {
            asignarInvitado(invitado.id, null);
        });

        // Selector oculto inicialmente
        const selector = document.createElement("select");
        selector.className = "selector-mover-mesa";
        selector.hidden = true;

        selector.add(new Option("Elegí una mesa", ""));

        todasLasMesas
            .filter(m =>
                m.id !== mesa.id &&
                todosLosInvitados.filter(
                    i => i.mesa_id === m.id
                ).length < m.capacidad
            )
            .forEach(m => {
                selector.add(new Option(m.nombre, String(m.id)));
            });

        // Mostrar u ocultar selector al tocar la flecha
        mover.addEventListener("click", () => {
            selector.hidden = !selector.hidden;

            if (!selector.hidden) {
                selector.focus();
            }
        });

        // Mover automáticamente al seleccionar destino
        selector.addEventListener("change", () => {
            if (!selector.value) return;

            selector.disabled = true;

            asignarInvitado(
                invitado.id,
                Number(selector.value)
            );
        });

        accionesInv.append(mover, quitar);

        fila.append(nombre, accionesInv, selector);
        lista.appendChild(fila);
        });

    detalle.appendChild(lista);
    const sinAsignadosVisibles = parrafo('Ningún invitado de esta mesa coincide con los filtros.');
    sinAsignadosVisibles.hidden = true;
    detalle.appendChild(sinAsignadosVisibles);
    const agregar=document.createElement('div');agregar.className='agregar-invitado-mesa';
    const tituloResultados = document.createElement('h3');
    tituloResultados.className = 'titulo-invitados-mesa';
    tituloResultados.textContent = 'Invitados disponibles';
    const resultados = document.createElement('ul');
    resultados.id = 'resultados-invitados-mesa';
    resultados.className = 'resultados-invitados-mesa';
    resultados.setAttribute('aria-label', 'Invitados sin mesa que coinciden con la búsqueda');
    buscador.setAttribute('aria-controls', resultados.id);
    const estadoBusqueda = parrafo('');
    estadoBusqueda.setAttribute('role', 'status');
    let asignandoId = null;
    function actualizarResultados() {
        const filtros = {texto: busquedaInvitadoMesa, deParteDe: parteInvitadosMesa};
        const candidatos = seleccionarInvitados(disponibles, filtros);
        const visibles = new Set(seleccionarInvitados(asignados, filtros).map(i => i.id));
        filasAsignadas.forEach(({invitado, fila}) => fila.hidden = !visibles.has(invitado.id));
        sinAsignadosVisibles.hidden = !asignados.length || visibles.size > 0;
        const completa = asignados.length >= mesa.capacidad;
        buscador.disabled = asignandoId !== null;
        filtroParte.disabled = asignandoId !== null;
        resultados.replaceChildren();
        candidatos.forEach(invitado => {
            const fila = document.createElement('li');
            fila.className = 'resultado-invitado-mesa';
            const datos = document.createElement('div');
            const nombre = document.createElement('span');
            nombre.textContent = `${invitado.nombre} ${invitado.apellido}`;
            const parte = document.createElement('small');
            parte.textContent = nombreParte(invitado.de_parte_de);
            datos.append(nombre, parte);
            const agregarBtn = boton(asignandoId === invitado.id ? 'Agregando…' : '+ Agregar', 'boton-agregar', async () => {
                if (asignandoId !== null || completa) return;
                asignandoId = invitado.id;
                actualizarResultados();
                try {await asignarInvitado(invitado.id, mesa.id);}
                finally {asignandoId = null; actualizarResultados();}
            });
            agregarBtn.type = 'button';
            agregarBtn.setAttribute('aria-label', `Agregar a ${invitado.nombre} ${invitado.apellido} a ${mesa.nombre}`);
            agregarBtn.disabled = completa || asignandoId !== null;
            fila.append(datos, agregarBtn);
            resultados.appendChild(fila);
        });
        if (!candidatos.length) {
            const vacio = document.createElement('li');
            vacio.className = 'resultados-invitados-vacio';
            vacio.textContent = disponibles.length ? 'No hay invitados sin mesa que coincidan con tu búsqueda.' : 'Todos los invitados ya tienen mesa.';
            resultados.appendChild(vacio);
        }
        estadoBusqueda.textContent = completa ? 'Esta mesa está completa.'
            : `${candidatos.length} ${candidatos.length === 1 ? 'invitado disponible' : 'invitados disponibles'}`;
    }
    buscador.addEventListener('input', () => {busquedaInvitadoMesa = buscador.value; actualizarResultados();});
    filtroParte.addEventListener('change', () => {parteInvitadosMesa = filtroParte.value; actualizarResultados();});
    agregar.append(tituloResultados, estadoBusqueda, resultados);
    detalle.insertBefore(agregar, tituloAsignados);
    actualizarResultados();
}

async function asignarInvitado(id,mesaId){
    try{await peticion(`/invitados/${id}/mesa`,opcionesJSON('PATCH',{mesa_id:mesaId}));await cargarDatos();}
    catch(e){alert(e.message);await cargarDatos();}
}

const modalMesa=$('modal-mesa'),formMesa=$('form-mesa');
$('agregar-mesa').addEventListener('click',()=>{
    mesaEnEdicionId=null;formMesa.reset();$('error-mesa').textContent='';
    $('titulo-modal-mesa').textContent='Agregar mesa';$('guardar-mesa').textContent='Crear mesa';
    modalMesa.showModal();
});
function abrirEdicionMesa(mesa){
    mesaEnEdicionId=mesa.id;$('nombre-mesa').value=mesa.nombre;$('forma-mesa').value=mesa.forma;
    $('capacidad-mesa').value=mesa.capacidad;$('error-mesa').textContent='';
    $('titulo-modal-mesa').textContent='Editar mesa';$('guardar-mesa').textContent='Guardar cambios';
    modalMesa.showModal();
}
$('cancelar-mesa').addEventListener('click',()=>modalMesa.close());
formMesa.addEventListener('submit',async evento=>{
    evento.preventDefault();
    if ($('guardar-mesa').disabled) return;
    const datos={nombre:$('nombre-mesa').value.trim(),forma:$('forma-mesa').value,capacidad:Number($('capacidad-mesa').value)};
    if(!datos.nombre){$('error-mesa').textContent='Ingresá un nombre';return;}
    const editando=mesaEnEdicionId!==null;
    if(!editando){const n=todasLasMesas.length;datos.x=25+(n%9)*155;datos.y=30+Math.floor(n/9)*155;}
    const url=editando?`/mesas/${mesaEnEdicionId}/datos`:'/mesas';
    $('guardar-mesa').disabled=true; $('cancelar-mesa').disabled=true;
    try{await peticion(url,opcionesJSON(editando?'PATCH':'POST',datos));modalMesa.close();mesaEnEdicionId=null;await cargarDatos();}
    catch(e){$('error-mesa').textContent=e.message;}
    finally{$('guardar-mesa').disabled=false; $('cancelar-mesa').disabled=false;}
});
async function eliminarMesa(mesa){
    if(!confirm(`¿Eliminar ${mesa.nombre}? Los invitados quedarán sin mesa, pero no se borrarán.`))return;
    try{await peticion(`/mesas/${mesa.id}`,{method:'DELETE'});mesaSeleccionadaId=null;await cargarDatos();}
    catch(e){alert(e.message);}
}

const modalObjeto=$('modal-objeto'),formObjeto=$('form-objeto');
const tipos={pista:['Pista de baile',5,4],novios:['Mesa de novios',4.5,1.625],dj:['Cabina DJ',2.75,1.625],barra:['Barra',4,1.625],buffet:['Mesa dulce',4,1.75],escenario:['Escenario',5.75,2.5],otro:['Otro elemento',3.25,2]};
function abrirFormularioObjeto(objeto = null) {
    objetoEnEdicionId = objeto ? objeto.id : null;
    formObjeto.reset();
    $('error-objeto').textContent = '';
    $('tipo-objeto').disabled = objeto !== null;
    $('nombre-objeto').readOnly = objeto !== null;
    $('titulo-modal-objeto').textContent = objeto ? 'Editar medidas del objeto' : 'Agregar elemento del salón';
    $('guardar-objeto').textContent = objeto ? 'Guardar cambios' : 'Agregar objeto';
    if (objeto) {
        $('tipo-objeto').value = objeto.tipo;
        $('nombre-objeto').value = objeto.nombre;
        $('ancho-objeto').value = objeto.ancho_m;
        $('largo-objeto').value = objeto.largo_m;
    }
    modalObjeto.showModal();
    $('ancho-objeto').focus();
}
$('agregar-objeto').addEventListener('click',()=>abrirFormularioObjeto());
$('cancelar-objeto').addEventListener('click',()=>{
    modalObjeto.close();
    objetoEnEdicionId = null;
});
$('tipo-objeto').addEventListener('change',()=>{
    const [nombre,ancho,largo]=tipos[$('tipo-objeto').value];
    $('nombre-objeto').value=nombre;$('ancho-objeto').value=ancho;$('largo-objeto').value=largo;
});
formObjeto.addEventListener('submit',async evento=>{
    evento.preventDefault();
    if ($('guardar-objeto').disabled) return;
    const editando = objetoEnEdicionId !== null;
    const n=objetosSalon.length;
    const datos={tipo:$('tipo-objeto').value,nombre:$('nombre-objeto').value.trim(),ancho_m:Number($('ancho-objeto').value),largo_m:Number($('largo-objeto').value),x:40+(n%5)*240,y:40+Math.floor(n/5)*190};
    if(!datos.nombre){$('error-objeto').textContent='Ingresá un nombre';return;}
    if (![datos.ancho_m, datos.largo_m].every(valor => Number.isFinite(valor) && valor > 0)) {
        $('error-objeto').textContent='Ingresá medidas mayores a cero en metros';return;
    }
    const url = editando ? `/objetos-salon/${objetoEnEdicionId}/medidas` : '/objetos-salon';
    const cuerpo = editando ? {ancho_m: datos.ancho_m, largo_m: datos.largo_m} : datos;
    $('guardar-objeto').disabled = true;
    $('cancelar-objeto').disabled = true;
    try{
        await peticion(url,opcionesJSON(editando ? 'PATCH' : 'POST',cuerpo));
        modalObjeto.close();
        objetoEnEdicionId = null;
        await cargarDatos();
    }
    catch(e){$('error-objeto').textContent=e.message;}
    finally{
        $('guardar-objeto').disabled = false;
        $('cancelar-objeto').disabled = false;
    }
});

for (const [dialogo,guardar] of [[modalMesa,'guardar-mesa'],[modalObjeto,'guardar-objeto']]) {
    dialogo.addEventListener('cancel', evento => {if ($(guardar).disabled) evento.preventDefault();});
}
cargarDatos();
