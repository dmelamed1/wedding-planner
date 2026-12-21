const $ = id => document.getElementById(id);
let verificar = null, recuperar = null, enlaceInvalido = false;
let ocupado = false, sesion = null;
function leerEnlace() {
    const fragmento = new URLSearchParams(location.hash.slice(1));
    verificar=fragmento.get('verificar');recuperar=fragmento.get('recuperar');
    enlaceInvalido=Boolean(verificar && recuperar) || [verificar,recuperar].some(t=>t!==null && !/^[A-Za-z0-9_-]{43}$/.test(t));
    if (location.hash) history.replaceState(null,'',location.pathname+location.search);
    if (enlaceInvalido) verificar=recuperar=null;
}
leerEnlace();

function mostrar(vista) {
    for (const id of ['login','registro','recuperacion','restablecer']) $(`form-${id}`).hidden = id !== vista;
    $('confirmar-email').hidden = vista !== 'verificar';
    document.querySelector('.login-tabs').hidden = !['login','registro'].includes(vista);
    $('tab-login').setAttribute('aria-pressed',String(vista==='login'));
    $('tab-registro').setAttribute('aria-pressed',String(vista==='registro'));
    $('login-error').textContent = '';
    const foco = {login:'login-email',registro:'registro-nombre',recuperacion:'recuperacion-email',restablecer:'nueva-password',verificar:'confirmar-verificacion'}[vista];
    $(foco)?.focus();
}
async function peticion(url, datos, csrf) {
    const respuesta = await fetch(url,{method:'POST',headers:{'Content-Type':'application/json',...(csrf ? {'X-CSRF-Token':csrf} : {})},body:JSON.stringify(datos),credentials:'same-origin'});
    const d = await respuesta.json();
    if (!respuesta.ok) throw new Error(typeof d.detail==='string' ? d.detail : 'Revisá los datos ingresados.');
    return d;
}
async function ejecutar(accion) {
    if (ocupado) return;
    ocupado = true;
    $('login-error').textContent = '';
    $('login-mensaje').textContent = '';
    document.querySelectorAll('button').forEach(b=>b.disabled=true);
    try {await accion();}
    catch (error) {$('login-error').textContent = error instanceof TypeError ? 'No se pudo conectar con el servidor.' : error.message;}
    finally {
        ocupado=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);
        if (location.hash) {leerEnlace();iniciarDesdeEnlace();}
    }
}
function verConfirmacion() {
    mostrar('verificar');
    $('confirmar-cuenta').textContent = `Vas a confirmar ${sesion.usuario.email}. Si el enlace corresponde a otra cuenta, cambiá de sesión.`;
}
$('tab-login').addEventListener('click',()=>mostrar('login'));
$('tab-registro').addEventListener('click',()=>mostrar('registro'));
$('olvido-password').addEventListener('click',()=>{
    verificar=null; $('recuperacion-email').value=$('login-email').value; mostrar('recuperacion');
});
document.querySelectorAll('[data-volver]').forEach(b=>b.addEventListener('click',()=>mostrar(b.closest('#form-restablecer') ? 'recuperacion' : 'login')));
$('form-login').addEventListener('submit',evento=>{
    evento.preventDefault();
    ejecutar(async()=>{
        await peticion('/auth/login',{email:$('login-email').value,password:$('login-password').value});
        $('login-password').value='';
        if (verificar) {
            const r = await fetch('/auth/me',{cache:'no-store',credentials:'same-origin'});
            if (!r.ok) throw new Error('Volvé a iniciar sesión para confirmar tu email.');
            sesion=await r.json();verConfirmacion();
        } else location.replace('/cuenta');
    });
});
$('form-registro').addEventListener('submit',evento=>{
    evento.preventDefault();
    if ($('registro-password').value!==$('registro-repetir').value) {$('login-error').textContent='Las contraseñas no coinciden.';return;}
    ejecutar(async()=>{
        const d=await peticion('/auth/registro',{nombre:$('registro-nombre').value,email:$('registro-email').value,password:$('registro-password').value});
        $('login-email').value=$('registro-email').value;
        $('form-registro').reset();mostrar('login');
        $('login-mensaje').textContent=d.mensaje+(d.verificacion_requerida ? ' Para confirmar el correo, abrí el enlace e iniciá sesión con la contraseña que elegiste.' : '');
    });
});
$('form-recuperacion').addEventListener('submit',evento=>{
    evento.preventDefault();ejecutar(async()=>{
        const d=await peticion('/auth/recuperacion',{email:$('recuperacion-email').value});
        $('login-mensaje').textContent=d.mensaje;
    });
});
$('form-restablecer').addEventListener('submit',evento=>{
    evento.preventDefault();
    if ($('nueva-password').value!==$('repetir-password').value) {$('login-error').textContent='Las contraseñas no coinciden.';return;}
    ejecutar(async()=>{
        const d=await peticion('/auth/restablecer',{token:recuperar,password:$('nueva-password').value,password_repetir:$('repetir-password').value});
        recuperar=null;$('form-restablecer').reset();mostrar('login');$('login-mensaje').textContent=d.mensaje;
    });
});
$('confirmar-verificacion').addEventListener('click',()=>ejecutar(async()=>{
    await peticion('/auth/verificar',{token:verificar},sesion.csrf_token);
    verificar=null;location.replace('/cuenta');
}));
$('cambiar-cuenta').addEventListener('click',()=>ejecutar(async()=>{
    await peticion('/auth/logout',{},sesion.csrf_token);sesion=null;mostrar('login');
    $('login-mensaje').textContent='Iniciá sesión con la cuenta a la que corresponde el enlace.';
}));

async function iniciarDesdeEnlace() {
  if (recuperar) mostrar('restablecer');
  else {
    try {
        const r=await fetch('/auth/me',{cache:'no-store',credentials:'same-origin'});
        if (r.ok) {
            sesion=await r.json();
            if (verificar) verConfirmacion();
            else if (!enlaceInvalido) location.replace('/cuenta');
        } else if (verificar) $('login-mensaje').textContent='Para confirmar tu email, iniciá sesión con la cuenta a la que enviamos el enlace.';
    } catch (_) { /* El formulario permite reintentar. */ }
  }
  if (enlaceInvalido) {
      mostrar('login');
      $('login-error').textContent='El enlace no es válido. Pedí otro enlace desde tu cuenta o desde Recuperar contraseña.';
  }
}
window.addEventListener('hashchange',()=>{
    if (!ocupado) {leerEnlace();iniciarDesdeEnlace();}
});
iniciarDesdeEnlace();
