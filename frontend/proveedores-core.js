export function filtrarProveedores(proveedores, {texto = '', categoria = 'todos', estado = 'todos', pago = 'todos', moneda = 'todos'} = {}) {
    const normalizar = valor => String(valor ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const palabras = normalizar(texto).trim().split(/\s+/).filter(Boolean);
    return proveedores.filter(p => {
        const buscable = normalizar([p.nombre, p.contacto, p.telefono, p.email, p.notas].join(' '));
        return palabras.every(palabra => buscable.includes(palabra))
            && (categoria === 'todos' || p.categoria === categoria)
            && (estado === 'todos' || p.estado === estado)
            && (pago === 'todos' || p.estado_pago === pago)
            && (moneda === 'todos' || p.moneda === moneda);
    });
}
