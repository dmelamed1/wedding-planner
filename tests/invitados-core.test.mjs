import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';

const fuente = readFileSync(new URL('../frontend/invitados-core.js', import.meta.url), 'utf8');
const {seleccionarInvitados, nombreParte} = await import(`data:text/javascript;base64,${Buffer.from(fuente).toString('base64')}`);
const invitados = [
    {id: 1, nombre: 'María José', apellido: 'Pérez', de_parte_de: 'novia', mesa_id: null},
    {id: 2, nombre: 'Mario', apellido: 'Pérez', de_parte_de: 'novio', mesa_id: null},
    {id: 3, nombre: 'María', apellido: 'Pérez', de_parte_de: 'novia', mesa_id: 7},
    {id: 4, nombre: 'Ana', apellido: 'García', de_parte_de: 'sin_definir', mesa_id: null}
];
const ids = (opciones) => seleccionarInvitados(invitados, opciones).map(i => i.id);

test('busca por nombre y apellido, con espacios y sin depender de tildes o mayúsculas', () => {
    assert.deepEqual(ids({texto: '  MARIA   pérez '}), [1, 3]);
    assert.deepEqual(ids({texto: 'jose'}), [1]);
    assert.deepEqual(ids({texto: 'garcia ana'}), [4]);
});

test('combina nombre, parte y disponibilidad sin incluir invitados que ya tienen mesa', () => {
    assert.deepEqual(ids({texto: 'perez', deParteDe: 'novia', sinMesa: true}), [1]);
    assert.deepEqual(ids({texto: 'perez', deParteDe: 'novio', sinMesa: true}), [2]);
    assert.deepEqual(ids({texto: 'maria', deParteDe: 'novio', sinMesa: true}), []);
    assert.deepEqual(ids({sinMesa: true}), [1, 2, 4]);
});

test('filtra invitados de una mesa por lado sin modificar los datos de ocupación', () => {
    const asignados = invitados.filter(i => i.mesa_id === 7);
    assert.equal(seleccionarInvitados(asignados, {deParteDe: 'novio'}).length, 0);
    assert.equal(asignados.length, 1);
    assert.equal(asignados[0].mesa_id, 7);
    assert.equal(seleccionarInvitados(asignados, {deParteDe: 'novia'}).length, 1);
});

test('mantiene accesibles los invitados existentes sin un lado definido', () => {
    assert.deepEqual(ids({deParteDe: 'sin_definir'}), [4]);
    assert.equal(seleccionarInvitados([{nombre: 'Ana', apellido: 'Paz'}], {deParteDe: 'sin_definir'}).length, 1);
    assert.equal(nombreParte(null), 'Sin definir');
    assert.equal(nombreParte('novia'), 'Novia');
});
