import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';

const fuente = readFileSync(new URL('../frontend/presupuesto-core.js', import.meta.url), 'utf8');
const {resumirGastos, distribuirRueda} = await import(`data:text/javascript;base64,${Buffer.from(fuente).toString('base64')}`);

const gastos = [
    {cargo: 'novio', estado: 'pagado', categoria: 'salon', importe_ars_centavos: 10025},
    {cargo: 'novia', estado: 'pendiente', categoria: 'catering', importe_ars_centavos: 20050},
    {cargo: 'compartido', estado: 'pagado', categoria: 'salon', importe_ars_centavos: 30075}
];

test('todos incluye una sola vez cada gasto, pagado y pendiente', () => {
    const resumen = resumirGastos(gastos);
    assert.equal(resumen.usado, 60150);
    assert.equal(resumen.pagado, 40100);
    assert.equal(resumen.pendiente, 20050);
    assert.equal(resumen.categorias.get('salon'), 40100);
});

test('cada persona incluye sus gastos y la mitad de los compartidos', () => {
    for (const [cargo, usado, cantidad] of [['novio', 25063, 2], ['novia', 35087, 2], ['compartido', 30075, 1]]) {
        const resumen = resumirGastos(gastos, cargo);
        assert.equal(resumen.usado, usado);
        assert.equal(resumen.gastos.length, cantidad);
        assert.equal(resumen.pagado + resumen.pendiente, usado);
        assert.equal(resumen.gastos.reduce((suma, gasto) => suma + gasto.importe_vista_centavos, 0), usado);
        assert.equal([...resumen.categorias.values()].reduce((suma, importe) => suma + importe, 0), usado);
    }
});

test('un compartido de 1000 pesos aporta 500 a cada persona y 1000 al total', () => {
    const compartido = [{cargo: 'compartido', estado: 'pendiente', categoria: 'otros', importe_ars_centavos: 100000}];
    assert.equal(resumirGastos(compartido, 'novio').pendiente, 50000);
    assert.equal(resumirGastos(compartido, 'novia').pendiente, 50000);
    assert.equal(resumirGastos(compartido, 'todos').usado, 100000);
    assert.equal(resumirGastos(compartido, 'compartido').usado, 100000);
    assert.equal(compartido[0].importe_vista_centavos, undefined);
});

test('las partes pagadas y pendientes suman exactamente el total, incluso con centavos impares', () => {
    const muestra = [...gastos, {cargo: 'compartido', estado: 'pendiente', categoria: 'catering', importe_ars_centavos: 1}];
    const todos = resumirGastos(muestra);
    const novio = resumirGastos(muestra, 'novio');
    const novia = resumirGastos(muestra, 'novia');
    for (const campo of ['usado', 'pagado', 'pendiente']) {
        assert.equal(novio[campo] + novia[campo], todos[campo]);
    }
    assert.equal(novio.categorias.get('salon') + novia.categorias.get('salon'), todos.categorias.get('salon'));
    assert.equal(novio.categorias.get('catering') + novia.categorias.get('catering'), todos.categorias.get('catering'));
    assert.equal(resumirGastos(muestra, 'compartido').usado, 30076);
    assert.ok([...novio.gastos, ...novia.gastos].every(gasto => Number.isInteger(gasto.importe_vista_centavos)));
});

test('centavos conservan precisión al sumar importes decimales', () => {
    const resumen = resumirGastos([10, 20].map(importe_ars_centavos => ({
        importe_ars_centavos, categoria: 'otros', cargo: 'novia', estado: 'pagado'
    })));
    assert.equal(resumen.usado, 30);
});

test('proveedores reparten el precio completo en mitades aunque pago y saldo tengan centavos impares', () => {
    const gastos = [
        {proveedor_id:1,cargo:'compartido',categoria:'salon',estado:'pagado',importe_ars_centavos:1,parte_novio_centavos:1,parte_novia_centavos:0},
        {proveedor_id:1,cargo:'compartido',categoria:'salon',estado:'pendiente',importe_ars_centavos:3,parte_novio_centavos:1,parte_novia_centavos:2}
    ];
    assert.equal(resumirGastos(gastos,'novio').usado,2);
    assert.equal(resumirGastos(gastos,'novia').usado,2);
    assert.equal(resumirGastos(gastos,'todos').usado,4);
});

test('la rueda reserva la parte no usada y empieza los segmentos consecutivos', () => {
    const segmentos = distribuirRueda(new Map([['salon', 2500], ['catering', 1000]]), 3500, 10000);
    assert.deepEqual(segmentos.map(s => [s.porcentaje, s.inicio]), [[25, 0], [10, 25]]);
});

test('sobrepresupuesto y total sin definir generan una rueda finita', () => {
    for (const total of [0, 100]) {
        const segmentos = distribuirRueda(new Map([['salon', 150], ['otros', 50]]), 200, total);
        assert.equal(segmentos.reduce((suma, s) => suma + s.porcentaje, 0), 100);
    }
    assert.deepEqual(distribuirRueda(new Map(), 0, 0), []);
    assert.equal(resumirGastos([]).usado, 0);
});
