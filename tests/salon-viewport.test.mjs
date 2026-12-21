import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
const source = readFileSync(new URL('../frontend/salon-viewport.js',import.meta.url),'utf8');
const {puntoDelPlano, ampliarDesde} = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
test('el punto bajo los dedos permanece fijo al cambiar la escala', () => {
    for (const zoom of [.15,.5,1,3]) {
        const original={x:-120,y:45,zoom:.75}, dedo={x:180,y:220};
        assert.deepEqual(puntoDelPlano(dedo,ampliarDesde(original,zoom,dedo)),puntoDelPlano(dedo,original));
    }
});
test('las coordenadas del plano conservan la escala al desplazar la vista', () => {
    assert.deepEqual(puntoDelPlano({x:100,y:200},{x:20,y:40,zoom:.5}),{x:160,y:320});
    assert.deepEqual(puntoDelPlano({x:250,y:500},{x:90,y:180,zoom:1}),{x:160,y:320});
});
