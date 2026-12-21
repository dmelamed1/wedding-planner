export function puntoDelPlano(punto, camara) {
    return {x: (punto.x - camara.x) / camara.zoom, y: (punto.y - camara.y) / camara.zoom};
}

export function ampliarDesde(camara, zoom, ancla) {
    const punto = puntoDelPlano(ancla, camara);
    return {zoom, x: ancla.x - punto.x * zoom, y: ancla.y - punto.y * zoom};
}

// Una sola superficie controla los punteros: un segundo dedo cancela el movimiento
// de un elemento antes de comenzar el zoom, sin enviar posiciones al servidor.
export function crearVistaSalon({superficie, plano, editable, seleccionar, guardar, informar}) {
    let camara = {x: 0, y: 0, zoom: 1};
    let gesto = null, guardando = false, iniciado = false, ajustado = false;
    let limites = {ancho: 1500, alto: 1050};
    const puntos = new Map();
    const movil = matchMedia('(max-width: 900px)');
    const modo = document.getElementById('modo-plano');
    modo.value = editable && !movil.matches ? 'mover' : 'recorrer';
    if (!editable) modo.querySelector('[value=mover]').remove();

    function pintar() {
        // Dejá un borde visible del plano para poder volver de un desplazamiento largo.
        const w = superficie.clientWidth, h = superficie.clientHeight;
        camara.x = Math.min(w - 40, Math.max(40 - limites.ancho * camara.zoom, camara.x));
        camara.y = Math.min(h - 40, Math.max(40 - limites.alto * camara.zoom, camara.y));
        plano.style.transform = `translate(${camara.x}px, ${camara.y}px) scale(${camara.zoom})`;
        superficie.dataset.modo = modo.value;
        document.getElementById('zoom-valor').textContent = `${Math.round(camara.zoom * 100)} %`;
        document.getElementById('zoom-menos').disabled = camara.zoom <= .15;
        document.getElementById('zoom-mas').disabled = camara.zoom >= 3;
    }
    function ampliar(zoom, ancla = {x: superficie.clientWidth / 2, y: superficie.clientHeight / 2}) {
        ajustado = false;
        camara = ampliarDesde(camara, Math.max(.15, Math.min(3, zoom)), ancla);
        pintar();
    }
    function ajustar() {
        const elementos = [...plano.querySelectorAll('[data-elemento]')];
        const ancho = Math.max(240, ...elementos.map(e => e.offsetLeft + e.offsetWidth + 24));
        const alto = Math.max(200, ...elementos.map(e => e.offsetTop + e.offsetHeight + 24));
        camara = {zoom: Math.max(.15, Math.min(1.5, (superficie.clientWidth - 32) / ancho, (superficie.clientHeight - 32) / alto)), x: 16, y: 16};
        ajustado = true;
        pintar();
    }
    function local(evento) {
        const rect = superficie.getBoundingClientRect();
        return {x: evento.clientX - rect.left, y: evento.clientY - rect.top};
    }
    function restaurar() {
        if (gesto?.tipo === 'elemento') {
            gesto.elemento.style.left = `${gesto.left}px`;
            gesto.elemento.style.top = `${gesto.top}px`;
        }
    }
    function comenzarPinza() {
        restaurar();
        const [a, b] = [...puntos.values()];
        const centro = {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2};
        gesto = {tipo: 'pinza', distancia: Math.max(1, Math.hypot(a.x-b.x,a.y-b.y)),
            zoom: camara.zoom, punto: puntoDelPlano(centro, camara)};
        ajustado = false;
    }
    superficie.addEventListener('pointerdown', evento => {
        if (evento.button !== 0 || guardando) return;
        evento.preventDefault();
        superficie.setPointerCapture(evento.pointerId);
        const punto = local(evento);
        puntos.set(evento.pointerId, punto);
        if (puntos.size >= 2) {comenzarPinza(); return;}
        const elemento = evento.target.closest('[data-elemento]');
        gesto = {tipo: elemento && editable && modo.value === 'mover' ? 'elemento' : 'recorrer',
            elemento, inicio: punto, camara: {...camara}, movio: false,
            left: elemento?.offsetLeft, top: elemento?.offsetTop};
    });
    superficie.addEventListener('pointermove', evento => {
        if (!puntos.has(evento.pointerId) || !gesto) return;
        const punto = local(evento);
        puntos.set(evento.pointerId, punto);
        if (gesto.tipo === 'pinza') {
            const [a, b] = [...puntos.values()];
            if (!b) return;
            const zoom = Math.max(.15, Math.min(3, gesto.zoom * Math.hypot(a.x-b.x,a.y-b.y) / gesto.distancia));
            camara = {zoom, x: (a.x+b.x)/2 - gesto.punto.x*zoom, y: (a.y+b.y)/2 - gesto.punto.y*zoom};
            pintar(); return;
        }
        const dx = punto.x - gesto.inicio.x, dy = punto.y - gesto.inicio.y;
        if (!gesto.movio && Math.hypot(dx,dy) < 6) return;
        gesto.movio = true;
        ajustado = false;
        if (gesto.tipo === 'elemento') {
            const e = gesto.elemento;
            e.style.left = `${Math.max(0, Math.min(limites.ancho-e.offsetWidth, gesto.left+dx/camara.zoom))}px`;
            e.style.top = `${Math.max(0, Math.min(limites.alto-e.offsetHeight, gesto.top+dy/camara.zoom))}px`;
        } else {
            camara.x = gesto.camara.x + dx; camara.y = gesto.camara.y + dy; pintar();
        }
    });
    async function terminar(evento, cancelado) {
        if (!puntos.has(evento.pointerId)) return;
        puntos.delete(evento.pointerId);
        if (cancelado) restaurar();
        if (gesto?.tipo === 'pinza' || puntos.size) {
            // Después de una pinza, el dedo restante sólo recorre: nunca selecciona ni guarda.
            const punto = [...puntos.values()][0];
            gesto = punto ? {tipo: 'recorrer', inicio: punto, camara: {...camara}, movio: true} : null;
            return;
        }
        const fin = gesto; gesto = null;
        if (!fin || cancelado) return;
        if (!fin.movio && fin.elemento) {seleccionar(fin.elemento); return;}
        if (fin.tipo !== 'elemento' || !fin.movio) return;
        const x = fin.elemento.offsetLeft, y = fin.elemento.offsetTop;
        if (x === fin.left && y === fin.top) return;
        guardando = true;
        superficie.setAttribute('aria-busy', 'true');
        informar('Guardando posición…');
        try {await guardar(fin.elemento, {x,y}); informar('Posición guardada.');}
        catch (error) {
            fin.elemento.style.left = `${fin.left}px`; fin.elemento.style.top = `${fin.top}px`;
            informar(`No se pudo guardar: ${error.message}`);
        } finally {guardando = false; superficie.setAttribute('aria-busy', 'false');}
    }
    superficie.addEventListener('pointerup', e => terminar(e, false));
    superficie.addEventListener('pointercancel', e => terminar(e, true));
    superficie.addEventListener('lostpointercapture', e => {
        if (puntos.has(e.pointerId)) terminar(e, true);
    });
    superficie.addEventListener('wheel', e => {
        if (puntos.size || guardando) return;
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) ampliar(camara.zoom*Math.exp(-e.deltaY*.006),local(e));
        else {ajustado=false; camara.x-=e.deltaX; camara.y-=e.deltaY; pintar();}
    }, {passive: false});
    superficie.addEventListener('keydown', e => {
        if (e.target.closest('[data-elemento]') && ['Enter', ' '].includes(e.key)) {
            e.preventDefault(); seleccionar(e.target.closest('[data-elemento]')); return;
        }
        if (e.target !== superficie) return;
        if (['+', '=','-'].includes(e.key)) {e.preventDefault(); ampliar(camara.zoom*(e.key==='-' ? 1/1.25 : 1.25));}
        const cambio = {ArrowLeft:[40,0],ArrowRight:[-40,0],ArrowUp:[0,40],ArrowDown:[0,-40]}[e.key];
        if (cambio) {e.preventDefault(); ajustado=false; camara.x+=cambio[0];camara.y+=cambio[1];pintar();}
    });
    modo.addEventListener('change', () => {restaurar();puntos.clear();gesto=null;pintar();});
    document.getElementById('zoom-mas').addEventListener('click', () => ampliar(camara.zoom*1.25));
    document.getElementById('zoom-menos').addEventListener('click', () => ampliar(camara.zoom/1.25));
    document.getElementById('zoom-ajustar').addEventListener('click', ajustar);
    new ResizeObserver(() => {if (iniciado) ajustado ? ajustar() : pintar();}).observe(superficie);
    return {
        actualizar(ancho, alto) {
            limites = {ancho, alto};
            if (!iniciado) {iniciado=true; movil.matches ? ajustar() : pintar();}
            else pintar();
        },
        centrar(elemento) {
            camara.x = superficie.clientWidth/2 - (elemento.offsetLeft+elemento.offsetWidth/2)*camara.zoom;
            camara.y = superficie.clientHeight/2 - (elemento.offsetTop+elemento.offsetHeight/2)*camara.zoom;
            ajustado=false; pintar();
        }
    };
}
