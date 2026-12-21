export function resumirGastos(gastos, cargo = 'todos') {
    const individual = cargo === 'novio' || cargo === 'novia';
    const visibles = gastos
        .filter(gasto => cargo === 'todos' || gasto.cargo === cargo || (individual && gasto.cargo === 'compartido'))
        .map(gasto => {
            let importe = gasto.importe_ars_centavos;
            if (individual && gasto.cargo === 'compartido') {
                // Se reparte después de convertir a pesos. Ambas partes suman el total exacto.
                const mitad = Math.floor(importe / 2);
                const parteProveedor = gasto[`parte_${cargo}_centavos`];
                importe = Number.isInteger(parteProveedor) ? parteProveedor : cargo === 'novio' ? importe - mitad : mitad;
            }
            return {...gasto, importe_vista_centavos: importe};
        });
    const categorias = new Map();
    let usado = 0, pagado = 0, pendiente = 0;
    for (const gasto of visibles) {
        const importe = gasto.importe_vista_centavos;
        usado += importe;
        if (gasto.estado === 'pagado') pagado += importe;
        else pendiente += importe;
        categorias.set(gasto.categoria, (categorias.get(gasto.categoria) || 0) + importe);
    }
    return {gastos: visibles, categorias, usado, pagado, pendiente};
}

export function distribuirRueda(categorias, usado, total) {
    const base = Math.max(usado, total);
    let acumulado = 0;
    return [...categorias].map(([categoria, importe]) => {
        const porcentaje = base > 0 ? importe / base * 100 : 0;
        const segmento = {categoria, importe, porcentaje, inicio: acumulado};
        acumulado += porcentaje;
        return segmento;
    });
}

export function dinero(centavos, moneda = 'ARS', codigo = false) {
    return new Intl.NumberFormat('es-AR', {
        style: 'currency', currency: moneda, currencyDisplay: codigo ? 'code' : 'symbol',
        minimumFractionDigits: 2, maximumFractionDigits: 2
    }).format(centavos / 100);
}
