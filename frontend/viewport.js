// El teclado virtual reduce el espacio disponible de los diálogos en móviles.
function actualizarAltoVisible() {
    const alto = window.visualViewport?.height ?? window.innerHeight;
    const inicio = window.visualViewport?.offsetTop ?? 0;
    const borde = Math.max(12, alto * .14);
    const estilos = document.documentElement.style;
    estilos.setProperty('--alto-visible', `${alto}px`);
    estilos.setProperty('--inicio-visible', `${inicio}px`);
    estilos.setProperty('--inicio-detalle', `${inicio + borde}px`);
    estilos.setProperty('--alto-detalle', `${Math.max(0, alto - borde - 12)}px`);
}
actualizarAltoVisible();
window.visualViewport?.addEventListener('resize', actualizarAltoVisible);
window.visualViewport?.addEventListener('scroll', actualizarAltoVisible);
window.addEventListener('resize', actualizarAltoVisible);
