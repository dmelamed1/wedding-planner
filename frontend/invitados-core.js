export function nombreParte(valor) {
    return {novio: 'Novio', novia: 'Novia', sin_definir: 'Sin definir'}[valor] || 'Sin definir';
}

export function seleccionarInvitados(invitados, {texto = '', deParteDe = 'todos', sinMesa = false} = {}) {
    const normalizar = valor => String(valor ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const palabras = normalizar(texto).trim().split(/\s+/).filter(Boolean);
    return invitados.filter(invitado => {
        const nombre = normalizar(`${invitado.nombre} ${invitado.apellido}`);
        const parte = invitado.de_parte_de || 'sin_definir';
        return palabras.every(palabra => nombre.includes(palabra))
            && (deParteDe === 'todos' || parte === deParteDe)
            && (!sinMesa || invitado.mesa_id == null);
    });
}
