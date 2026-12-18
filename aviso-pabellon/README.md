# Aviso de pabellón (versión simple)

Sube la **tabla quirúrgica** del día, revisa a quién le toca qué pabellón y cirugía, y envía **un correo por persona**.
Es un proyecto independiente y más simple que `../notificador` (sin confirmaciones, versiones ni WhatsApp/SMS).

## Uso

```bash
./iniciar.sh          # la primera vez instala lo necesario
```
Abrir en el navegador: **http://192.168.100.96:8200** (desde la red de la oficina).

1. Suba el Excel de la tabla quirúrgica.
2. La primera vez, escriba el correo de cada persona (“Correos que faltan”). Queda guardado.
3. Revise la lista y el correo de ejemplo. En la columna **Enviar** vienen marcados todos los que se pueden enviar; desmarque a quien no quiera avisar (o use “Marcar todos” / “Desmarcar todos”). Luego marque la casilla de confirmación y presione **Enviar**: solo se envían los marcados.

## Ingreso de información (cirugías a mano)
Pestaña **«Ingreso de información»**: para agregar cirugías sin Excel (o además del Excel del mismo día).
- Escriba su nombre en «¿Quién ingresa?» (queda en el historial) y elija la fecha de la tabla.
- Formulario: pabellón (obligatorio), especialidad, hora (vacía = turno sin hora), procedimiento (opcional, **nunca
  datos del paciente**: si parece tener RUT, ficha o edad, no se guarda) y los 6 cargos del equipo (se puede escribir
  «ANA P. - LUIS R.», «POR CONFIRMAR» o un horario parcial «ANA P. (17-20)», igual que en la tabla).
- Botones: **Guardar**, **Guardar y crear otra** (mantiene pabellón, especialidad y equipo), **Guardar borrador**
  (no genera avisos) y **Limpiar**. «Copiar el equipo de la cirugía anterior» trae el equipo del mismo pabellón.
- La revisión es al instante: posible duplicado (mismo pabellón y hora, también contra el Excel cargado; se guarda
  solo si marca «Es otra cirugía»), persona en dos pabellones a la misma hora, cargos que faltan.
- Lo guardado aparece en **«Enviar avisos»**: junto con el Excel del mismo día, o solo (elija el día en
  «…o use una tabla del día ya guardada»). Pasa por las mismas reglas y genera los mismos correos que el Excel.
- Se guarda en `datos/tablas/AAAA-MM-DD.json` y cada cambio en `AAAA-MM-DD.historial.jsonl` (sin datos de pacientes).
- La pestaña tiene tres vistas: **«Cirugías del día»**, **«＋ Nueva cirugía»** (el formulario) y **«Agregar varias»**.
- **La planilla se guarda al subirla** en «Enviar avisos», como «tabla del día» (sin datos del paciente; el Excel
  mismo no se guarda). Cada cirugía queda con un ID (E-001…) y se puede editar, eliminar, revisar y deshacer como
  las ingresadas a mano. Las que nadie toca se avisan exactamente como antes; una editada manda sobre la planilla.
  Sin subir el archivo, «Enviar avisos» ofrece las tablas ya guardadas.
- **Volver a subir la planilla del mismo día**: si es la misma, no pasa nada; si solo se corrieron filas, se
  actualiza sola. Si cambian cirugías, se muestran las diferencias (iguales, nuevas, con diferencias, ya no
  aparecen) con una casilla por cirugía y **no se cambia nada hasta presionar «Aplicar»** (mientras tanto los
  avisos usan la tabla guardada). Por defecto: se usa la planilla nueva, se agregan las nuevas y se eliminan
  (de forma recuperable) las que ya no aparecen; **en lo editado en la app se mantiene lo editado**.
- **Desde el celular**: abra la misma dirección de red local (por ejemplo `http://IP-DEL-COMPUTADOR:8200`)
  con el teléfono conectado a la misma red. «Ingreso de información» pasa sola a la **vista celular**: tarjetas
  con filtros, botón flotante «＋ Nueva cirugía», detalle en pantalla propia con la barra de acciones abajo y
  botones de 48 px. No ofrece pegar desde Excel (use «Guardar y crear otra»). El interruptor «📱 Vista
  celular» la activa o desactiva si el teléfono no se reconoce. El paquete para Windows atiende solo al mismo
  computador, así que no sirve para el celular.
- **Cirugías del día**: todas las del día, a mano y de la planilla guardada. Arriba, un resumen que filtra al hacer clic (Total, Completas, Pendientes, Para revisar,
  Desde Excel, A mano, Borradores, Eliminadas); además buscador (persona, procedimiento, cirujano/a o ID), filtro por
  pabellón, orden y vista «Tabla», «Desplegable» o «Por pabellón». En «Desplegable», al presionar una cirugía se
  despliega hacia abajo todo lo ingresado (cirujano/a, insumos, equipo, problemas) con sus botones; «Desplegar
  todas» las abre de una vez. En «Tabla», marque filas para:
  - **Editar** (una a la vez, en el formulario). Si otra persona la cambió mientras usted editaba, no se pisan
    sus cambios: se avisa y hay que volver a abrirla.
  - **Duplicar**: la copia queda como **borrador** (no genera avisos repetidos) hasta que le cambie la hora o el
    pabellón y presione «Guardar cambios».
  - **Exportar a Excel** (las marcadas o, si no hay, todas las que se muestran).
  - **Eliminar**, con confirmación en la misma pantalla. Es lógica: deja de generar avisos y se puede **Recuperar**
    desde «Eliminadas» (si mientras tanto se ingresó otra igual, vuelve como borrador).
- **Detalle** (marque una sola fila): origen y estado; **problemas**, cada uno con su sugerencia y el botón
  **«Dejar como está (revisado)»** (deja de contar para «Para revisar»; en un posible duplicado equivale a marcar
  «Es otra cirugía»); pabellón, hora y procedimiento; el equipo completo (lo que falta, en ámbar); y el
  **historial** (quién, cuándo y qué cambió) con **«Deshacer»** por cambio. Deshacer nunca borra historia: anota un
  cambio nuevo, que también se puede deshacer. Si esos datos se volvieron a cambiar después, hay que deshacer
  primero lo más reciente; si al deshacer quedaría igual a otra cirugía, queda como borrador.
- **Resumen del día**: totales (cirugías, completas, pendientes, para revisar, personas con aviso, cargos por
  confirmar) y, por pabellón, cada cirugía con su cirujano/a, insumos y equipo. Se puede descargar en Excel.
- **Detalle de la cirugía** (opcional, sección 4 del formulario): **Cirujano/a** e **Insumos y equipamiento**
  (cajas, equipos, materiales). Van en el correo de todo el equipo; al cirujano/a no se le envía aviso.
- **Agregar varias**: copie desde su planilla filas con 9 columnas en este orden: Pabellón, Hora, Procedimiento y
  los 6 cargos, y péguelas con Ctrl+V. La vista previa dice qué fila se agrega y por qué se omiten las demás (sin
  pabellón, hora no reconocida, datos del paciente o igual a otra ya ingresada). Horas de 1 a 7 = de la tarde.

## Reglas
- Un correo por persona y día con todas sus cirugías: hora estimada, pabellón, especialidad, cargo y procedimiento;
  bajo cada cirugía, si se conocen, el **cirujano/a** y los **insumos**.
- **Del paciente solo se usa el procedimiento**: nombre, RUT, ficha, edad y diagnóstico nunca se leen ni se guardan.
  De la planilla también se toman la línea del cirujano/a («DR./DRA.») y la de insumos (las que van entre el
  procedimiento y el cirujano). Si la línea de insumos trae datos de salud del paciente (alergia, aislamiento,
  infección…), **se omite entera** y queda en «Revisar en la tabla»: escriba a mano solo los materiales (ej.
  «Insumos libres de látex»). El formulario rechaza esos datos con el mismo filtro.
  El Excel se procesa en memoria y no se guarda.
- Al cirujano no se le avisa; tampoco a cargos “POR CONFIRMAR”. La parte final de la tabla (turnos de anestesia,
  recuperación, arco C…) se muestra, pero no se incluye.
- `2H`, `3H`… se leen como 14:00, 15:00…
- **Revisar en la tabla** agrupa lo dudoso (horas que no calzan, nombres cruzados entre columnas B y D, equipos o cirugías sin pareja, cargos por confirmar), dice qué hizo la app y a quién afecta (⚠️ en el paso 2). Una hora dudosa se puede **corregir en la app**: los correos de ese equipo usan la hora corregida (no cambia a quien tiene horario propio, ej. “(17-20)”). También se puede elegir **qué columna vale (D por defecto, o B)** cuando hay nombres cruzados, y **escribir quién cubre un cargo “por confirmar”** (opcional; vacío = no se avisa a nadie; si la persona no tiene correo, aparece en «Correos que faltan»). Las correcciones duran mientras la página esté abierta. Bajo la tabla del paso 2 hay una simbología de los íconos (⚠️ 🟢 🔵 ⚪ 🟠).
- No se reenvía un correo idéntico. Si se sube una tabla corregida, quien tenga cambios aparece como
  “Cambió: enviar actualización” y su correo sale con el asunto “ACTUALIZACIÓN: …”.
- Si se sube una planilla que ya se envió (misma fecha), la app pregunta: **mantener lo enviado** (solo pendientes
  y cambios) o **tratarla como nueva** (todos otra vez; quienes ya la habían recibido, con asunto “CORRECCIÓN: …”).
  Lo enviado después de elegir “como nueva” sí cuenta, para no duplicar correos.
- “Ya enviado” queda sin marcar. Para reenviar: active **Incluir ya enviados** y presione “Marcar todos”,
  o márquelos a mano. Todo reenvío sale con asunto “CORRECCIÓN: …”.
- Si se corrige el correo de alguien, lo enviado a la dirección anterior no cuenta.

## Correo real (por defecto: modo prueba)
Sin archivo `.env` la app está en **modo prueba**: no envía nada y guarda los correos en `datos/bandeja_prueba.txt`.
Para enviar de verdad: `cp .env.example .env`, complete la cuenta (Gmail necesita una *contraseña de aplicación*),
cambie `MODO=real` y reinicie la app. El archivo `.env` contiene la contraseña: no lo comparta.
La cuenta también se puede configurar en la app (barra lateral, “Configurar cuenta”), solo desde el mismo computador donde corre la app: se prueba la conexión y se guarda únicamente si funciona.
Para cambiar la cuenta o la contraseña desde una terminal: `.venv/bin/python cambiar_clave.py`.
Nombre en el encabezado (opcional): `NOMBRE_SERVICIO=Pabellón Quirúrgico Central` en `.env`.

Luego use **“Enviarme una prueba”** (barra lateral): manda un solo correo a su dirección para comprobar la cuenta
sin avisar a nadie del personal.

## Archivos
- `lector.py`: lee la tabla quirúrgica en dos pasos: `leer_excel` (estructura sin datos del paciente: la «tabla del
  día») y `armar_datos` (reglas: participaciones, observaciones, cargos por confirmar).
- `tabla_dia.py`: guarda las cirugías ingresadas a mano y sus reglas propias (duplicados, choques de horario).
- `ingreso.py`: la pestaña «Ingreso de información».
- `revision.py`: «Revisar en la tabla» y la parte final ordenada.
- `avisos.py`: agrupa por persona, redacta el correo y evita duplicados.
- `correo.py`: envío SMTP o modo prueba.
- `app.py`: la pantalla (Streamlit).
- `datos/directorio.csv`: nombre en la tabla → correo (se puede abrir en Excel). `datos/envios.csv`: registro de envíos.

## Pruebas
```bash
.venv/bin/python -m pytest -q
```
