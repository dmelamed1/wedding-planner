import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
const fuente = readFileSync(new URL('../frontend/proveedores-core.js', import.meta.url), 'utf8');
const {filtrarProveedores} = await import(`data:text/javascript;base64,${Buffer.from(fuente).toString('base64')}`);
const proveedores = [
    {id:1,nombre:'Salón Las Rosas',contacto:'María Pérez',email:'maria@example.com',telefono:'123456',notas:'Incluye mesas',categoria:'salon',estado:'contratado',estado_pago:'parcial',moneda:'ARS'},
    {id:2,nombre:'Flores del Sur',contacto:'Ana',email:'ana@example.com',telefono:'987654',categoria:'decoracion',estado:'cotizado',estado_pago:'sin_pagos',moneda:'USD'}
];
test('busca mientras se escribe por nombre, contacto, telefono, email y notas', () => {
    for (const texto of ['ros','MARIA perez','1234','maria@example','incluye mesas']) {
        assert.deepEqual(filtrarProveedores(proveedores,{texto}).map(p=>p.id),[1]);
    }
});
test('combina categoria, estado, pagos y moneda', () => {
    assert.deepEqual(filtrarProveedores(proveedores,{texto:'ros',categoria:'salon',estado:'contratado',pago:'parcial',moneda:'ARS'}).map(p=>p.id),[1]);
    assert.deepEqual(filtrarProveedores(proveedores,{texto:'ros',moneda:'USD'}),[]);
    assert.deepEqual(filtrarProveedores(proveedores,{pago:'sin_pagos'}).map(p=>p.id),[2]);
    assert.equal(filtrarProveedores(proveedores).length,2);
});
