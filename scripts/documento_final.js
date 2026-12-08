const fs = require("fs");
const path = require("path");
const { Document, Packer, Paragraph, TextRun, ImageRun, Table, TableRow, TableCell, AlignmentType, WidthType, ShadingType, BorderStyle,
  LevelFormat, Footer, PageNumber, PageBreak, HeadingLevel } = require("docx");
const { imageSize } = (() => { try { return require("image-size"); } catch (e) { return {}; } })();

const FIG = "/home/claude/credismart-datos/salidas/figuras/";
const FONT = "Times New Roman";
const W = 9360; // ancho útil (DXA) en carta con márgenes de 1"

// ---------- utilidades ----------
function runs(texto, base = {}) {
  const out = [];
  texto.split(/(\*\*[^*]+\*\*)/).forEach((t) => {
    if (!t) return;
    if (t.startsWith("**")) out.push(new TextRun({ text: t.slice(2, -2), bold: true, font: FONT, size: 24, ...base }));
    else out.push(new TextRun({ text: t, font: FONT, size: 24, ...base }));
  });
  return out;
}
const P = (t, o = {}) => new Paragraph({ children: runs(t, o.run || {}), alignment: o.align ?? AlignmentType.JUSTIFIED, spacing: { after: 160, line: 360, ...(o.spacing || {}) }, keepNext: o.keepNext });
const H1 = (t, salto = false) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text: t, font: FONT, size: 28, bold: true })], spacing: { before: 480, after: 200 }, keepNext: true, pageBreakBefore: salto });
const H2 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun({ text: t, font: FONT, size: 24, bold: true })], spacing: { before: 240, after: 120 }, keepNext: true });
const B = (t, nivel = 0) => new Paragraph({ children: runs(t), numbering: { reference: "vinetas", level: nivel }, alignment: AlignmentType.JUSTIFIED, spacing: { after: 80, line: 320 } });
let lista = 0;
const N = (t) => new Paragraph({ children: runs(t), numbering: { reference: "numeros", level: 0, instance: lista }, alignment: AlignmentType.JUSTIFIED, spacing: { after: 80, line: 320 } });
const brk = () => new Paragraph({ children: [new PageBreak()] });

let nFig = 0, nTab = 0;
function sizeOf(file) {
  const buf = fs.readFileSync(file);
  // PNG: ancho y alto en los bytes 16-23
  return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20), buf };
}
function fig(nombre, pie, anchoPulg = 6.5) {
  const { w, h, buf } = sizeOf(FIG + nombre);
  const ancho = anchoPulg * 96, alto = ancho * h / w;
  nFig += 1;
  return [
    new Paragraph({ children: [new ImageRun({ type: "png", data: buf, transformation: { width: Math.round(ancho), height: Math.round(alto) },
      altText: { title: `Figura ${nFig}`, description: pie, name: nombre } })], alignment: AlignmentType.CENTER, spacing: { before: 120, after: 60 }, keepNext: true }),
    new Paragraph({ children: [new TextRun({ text: `Figura ${nFig}. `, bold: true, italics: true, font: FONT, size: 20 }), new TextRun({ text: pie, italics: true, font: FONT, size: 20 })],
      alignment: AlignmentType.CENTER, spacing: { after: 240 } }),
  ];
}
const borde = { style: BorderStyle.SINGLE, size: 4, color: "999999" };
const bordes = { top: borde, bottom: borde, left: borde, right: borde };
function tabla(titulo, encabezados, filas, anchos, opts = {}) {
  nTab += 1;
  const total = anchos.reduce((a, b) => a + b, 0);
  const celda = (texto, i, enc, fila) => new TableCell({
    borders: bordes, width: { size: anchos[i], type: WidthType.DXA },
    shading: enc ? { fill: "D9E2F3", type: ShadingType.CLEAR, color: "auto" } : (opts.resaltar && opts.resaltar(fila) ? { fill: "F2F2F2", type: ShadingType.CLEAR, color: "auto" } : undefined),
    margins: { top: 50, bottom: 50, left: 90, right: 90 },
    children: [new Paragraph({ children: runs(String(texto), { size: 19, bold: enc ? true : undefined }), alignment: (opts.derecha || []).includes(i) && !enc ? AlignmentType.RIGHT : AlignmentType.LEFT, spacing: { after: 0, line: 260 } })],
  });
  return [
    new Paragraph({ children: [new TextRun({ text: `Tabla ${nTab}. `, bold: true, font: FONT, size: 22 }), new TextRun({ text: titulo, italics: true, font: FONT, size: 22 })], spacing: { before: 200, after: 80 }, keepNext: true }),
    new Table({ width: { size: total, type: WidthType.DXA }, columnWidths: anchos,
      rows: [new TableRow({ tableHeader: true, children: encabezados.map((t, i) => celda(t, i, true)) }), ...filas.map((f) => new TableRow({ cantSplit: true, children: f.map((t, i) => celda(t, i, false, f)) }))] }),
    new Paragraph({ children: [], spacing: { after: 120 } }),
  ];
}
const nota = (t) => new Paragraph({ children: runs(t, { size: 20, italics: true }), alignment: AlignmentType.JUSTIFIED, spacing: { after: 200, line: 280 } });

// ---------- datos ----------
const r = JSON.parse(fs.readFileSync("/home/claude/credismart-datos/salidas/metricas.json"));
const v = JSON.parse(fs.readFileSync("/home/claude/credismart-datos/salidas/valor.json"));
const e = JSON.parse(fs.readFileSync("/home/claude/credismart-datos/salidas/eda_resumen.json"));
const pc = (x, d = 1) => (100 * x).toFixed(d).replace(".", ".") + " %";
const f3 = (x) => x.toFixed(3);
const L = (x) => "L " + x.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 0 });
const mp = r.metricas_prueba, mf = mp["Modelo final"], ic = r.bootstrap.ic95, dv = r.bootstrap.logistica_vs, op = r.operacion;
const t = (arr, g) => arr.find((z) => z.grupo === g).tasa;

// ---------- contenido ----------
const portada = [
  new Paragraph({ children: [new TextRun({ text: "CENTRO UNIVERSITARIO TECNOLÓGICO", font: FONT, size: 32, bold: true, underline: {} })], alignment: AlignmentType.CENTER, spacing: { before: 400, after: 0 } }),
  new Paragraph({ children: [new TextRun({ text: "CEUTEC", font: FONT, size: 32, bold: true, underline: {} })], alignment: AlignmentType.CENTER, spacing: { after: 480 } }),
  new Paragraph({ children: [new ImageRun({ type: "png", data: fs.readFileSync(FIG + "logo_ceutec.png"), transformation: { width: 300, height: 82 }, altText: { title: "CEUTEC", description: "Logo de CEUTEC", name: "logo" } })], alignment: AlignmentType.CENTER, spacing: { after: 480 } }),
  ...[["Asignatura", "Ciencia de Datos II"], ["Sección", "773"], ["Docente", "Ing. Naomy Zoey Rios Reyes"], ["Proyecto final", "CrediSmart: alerta temprana de atraso para priorizar la cobranza"],
    ["Alumno", "David Joel Rivas Ortega"], ["Cuenta", "62311022"], ["Sede", "Sede Central"]].flatMap(([a, b]) => [
    new Paragraph({ children: [new TextRun({ text: a + ":", font: FONT, size: 26, bold: true })], alignment: AlignmentType.CENTER, spacing: { after: 40 } }),
    new Paragraph({ children: [new TextRun({ text: b, font: FONT, size: 26 })], alignment: AlignmentType.CENTER, spacing: { after: 160 } })]),
  new Paragraph({ children: [new TextRun({ text: "San Pedro Sula, 8 de diciembre del 2026", font: FONT, size: 26 })], alignment: AlignmentType.CENTER, spacing: { before: 360 } }),
];

const resumen = [
  new Paragraph({ children: [new TextRun({ text: "Resumen ejecutivo", font: FONT, size: 28, bold: true })], spacing: { before: 0, after: 200 } }),
  P("CrediSmart es un sistema web de gestión de préstamos que ya existe y está en producción. Hoy detecta la mora cuando la cuota **ya venció**. Este proyecto le agrega un componente de ciencia de datos que la **anticipa**: tres días antes de cada vencimiento estima la probabilidad de que la cuota se pague con más de siete días de atraso y ordena la agenda de cobranza con las razones de cada puntaje. El puntaje prioriza el trabajo del prestamista; no aprueba ni niega préstamos."),
  P(`Con datos generados con las reglas de negocio del sistema (400 clientes, 18 meses), un ETL automatizado hacia un modelo dimensional en PostgreSQL y una regresión logística validada en el tiempo, el modelo obtuvo un **AUC-ROC de ${f3(mf.auc_roc)}** en un periodo de prueba de seis meses que nunca vio. Contactando al 30 % de las cuotas con mayor puntaje, el prestamista llega al **${pc(mf.ganancia_30, 0)} de los atrasos**; con la Guía de riesgo que CrediSmart muestra hoy llegaría al ${pc(mp["Guía de riesgo actual (CrediSmart)"].ganancia_30, 0)}, y al azar, al 30 %. Para alcanzar el 60 % de los atrasos, el modelo necesita contactar al ${pc(v.comparacion[0].contactos_para_capturar_60, 0)} de las cuotas, frente al ${pc(v.comparacion[1].contactos_para_capturar_60, 0)} de la Guía actual y el ${pc(v.comparacion[3].contactos_para_capturar_60, 0)} al azar. Las dos metas fijadas en el avance se cumplen.`),
  P(`En dinero: cada mes vencen unas ${v.cuotas_por_mes.toFixed(0)} cuotas y ${v.atrasos_por_mes.toFixed(0)} terminan con más de siete días de atraso. Si un contacto preventivo evita la cuarta parte de esos atrasos (supuesto que debe medirse con un piloto), llegarían a tiempo **${L(v.escenarios[1].lempiras_que_llegan_a_tiempo_mes)} al mes** y la tasa de atraso bajaría de ${v.escenarios[1].tasa_atraso_7d_antes} % a ${v.escenarios[1].tasa_atraso_7d_despues} %. El componente ya se conecta a CrediSmart por su API de solo lectura y califica la cartera real del sistema.`),
];

const s1 = [
  H1("1. Descripción del proyecto original", true),
  P("CrediSmart es un sistema web de gestión de préstamos que nació en la clase de Ingeniería de Software II con un cliente real: Mauricio Mejía, prestamista independiente de San Nicolás, Copán, dueño del negocio Crédito Inteligente. Durante el desarrollo el producto evolucionó a una **plataforma para varios prestamistas formales de Honduras**: cada negocio es una organización aislada de las demás, con su propia cartera, sus cobradores y su portal de clientes. Por eso lo tomamos como base: no partimos de un caso inventado, sino de un sistema que existe, está publicado y tiene un problema de negocio concreto sobre el cual los datos pueden aportar."),
  H2("1.1 Cómo operaba el negocio antes del sistema"),
  P("El prestamista llevaba el control de su capital en un bloc de notas y con una calculadora. Los interesados le escribían por WhatsApp; si respondían, les hacía cinco preguntas y, a partir de las respuestas, se formaba una idea de si el perfil aplicaba. El contrato salía de una plantilla de Word que el cliente llenaba a mano y no se entregaban recibos. Para saber cuánto capital tenía colocado, cuánto interés estaba ganando o quién estaba atrasado tenía que sumar y revisar sus notas. Al crecer la cartera, cada consulta le consumía más tiempo y dejaba vacíos, como pagos sin respaldo o cobros que se olvidaban."),
  H2("1.2 Qué hace CrediSmart"),
  P("El sistema acompaña el ciclo completo de un crédito:"),
  B("**Evaluación:** el interesado responde las preguntas desde su teléfono y un motor de reglas explicables indica si el perfil aplica, no aplica o requiere revisión; la decisión final siempre la toma el prestamista."),
  B("**Aprobación:** se definen monto, interés (plano, sobre saldo o solo interés), frecuencia y plazo; el sistema genera el plan de pagos, la tasa efectiva anual y el contrato y pagaré en PDF."),
  B("**Cobro:** cada pago se aplica en el orden mora, interés y capital, empezando por la cuota más vieja; se emite un recibo con código QR verificable y se lleva una bitácora de contactos y promesas de pago. Funciona sin internet (PWA con cola local)."),
  B("**Control:** tablero con capital colocado y disponible, intereses ganados y cartera en riesgo (PAR 7 y PAR 30), contabilidad de partida doble y una **Guía de riesgo** por cliente basada en reglas sobre su historial (sin historial, bajo, medio o alto)."),
  B("**Integración:** una API de **solo lectura** para terceros (claves cs_live_…, 60 peticiones por minuto) que entrega préstamos, cuotas y pagos. Es la puerta por la que se conecta el componente de este proyecto."),
  H2("1.3 Cómo está construido"),
  P("Es un monorepo en TypeScript: la interfaz con React 19 y Vite, la API con Fastify 5 y los datos en PostgreSQL alojado en Supabase, con SQL escrito a mano y sin ORM (32 migraciones versionadas). La arquitectura es un monolito modular con enfoque hexagonal: las reglas del negocio (cuotas, mora, tasas, contabilidad) están aisladas de la base de datos y del framework. El dinero se maneja en centavos enteros, los pagos son inmutables (los errores se corrigen con reversos) y la bitácora de auditoría está encadenada con hashes. Se despliega con Docker en Render, con integración continua en GitHub Actions y **1,439 pruebas automáticas**."),
  H2("1.4 Qué le falta desde el punto de vista de los datos"),
  P("CrediSmart registra con detalle cada cuota, cada pago y cada atraso, y su tablero describe con precisión lo que **ya pasó**. Su Guía de riesgo mira al cliente completo, con umbrales fijos, y no distingue entre las cuotas que están por vencer. Lo que el sistema no hace es anticipar: la mora se detecta cuando la cuota ya venció, es decir, cuando el cobro ya llegó tarde. Ese vacío es el que ataca el componente de ciencia de datos de este documento."),
];

const s2 = [
  H1("2. Problema seleccionado"),
  H2("2.1 Contexto del problema"),
  P("El prestamista cobra cuotas semanales, quincenales o mensuales a decenas de clientes a la vez. Hoy el sistema le muestra los cobros del día y la lista de morosos, pero las cuotas que están por vencer aparecen todas con el mismo peso. Su tiempo para llamar, escribir o visitar es limitado y tiene que decidir a quién contactar primero. Esa decisión la toma con memoria e intuición: sabe que cierto cliente suele fallar a fin de mes o que quienes trabajan por jornal pagan mejor justo después del día de pago. Es un criterio valioso, pero no es repetible, no queda medido y depende de que él esté disponible."),
  H2("2.2 Planteamiento"),
  P("**De las cuotas que están próximas a vencer, ¿cuáles tienen mayor probabilidad de pagarse con más de siete días de atraso?** Elegimos siete días porque coincide con el indicador PAR 7 que el tablero ya presenta, de modo que el resultado se compara directamente con una métrica que el prestamista entiende. La predicción se hace **tres días antes del vencimiento**, el margen mínimo razonable para recordar el pago o llamar. Esto obliga a una disciplina: el modelo solo usa información conocida en ese momento; cualquier dato posterior al corte se excluye para evitar fuga de información."),
  H2("2.3 Variable que queremos predecir"),
  P("**atraso_7d** vale 1 cuando la cuota quedó saldada más de siete días después de su vencimiento, o sigue sin pagarse pasados esos siete días, y 0 en cualquier otro caso. Las cuotas cuyo resultado todavía no se puede observar (vencieron hace menos de ocho días al corte de los datos) se excluyen del entrenamiento y se conservan para calificarlas."),
  H2("2.4 Decisión que se apoya y límites de uso"),
  P("El resultado sirve para una sola decisión: **ordenar la agenda de cobranza y adelantar el contacto con las cuotas de mayor riesgo**. No se usa para aprobar ni negar préstamos. Un puntaje que decide quién recibe crédito exige un estándar de equidad y de justificación que estos datos no sostienen. Usarlo para priorizar el cobro, con las razones a la vista y la decisión final en manos del prestamista, es coherente con el principio del sistema: explicable antes que inteligente; la tecnología asiste, pero no decide sobre las personas."),
  H2("2.5 Por qué es un problema de ciencia de datos"),
  P("Si el riesgo dependiera de una sola variable bastaría una regla fija. Pero el atraso surge de varios factores a la vez: el historial del cliente, el momento del mes en que vence la cuota frente a su día de cobro, el peso de la cuota sobre su ingreso, la frecuencia de pago y la temporada. Un modelo estadístico permite pesar esos factores en conjunto, medir qué tan bien funciona con datos que no vio y reportar el error de manera honesta, algo que la intuición no puede hacer."),
];

const s3 = [
  H1("3. Objetivos"),
  H2("3.1 Objetivo general"),
  P("Diseñar e implementar un componente de ciencia de datos que estime la probabilidad de atraso de las cuotas próximas a vencer en CrediSmart y que, conectado al sistema, permita al prestamista priorizar su cobranza con criterios consistentes, medibles y explicables."),
  H2("3.2 Objetivos específicos"), (lista = 1, null),
  N("Construir un conjunto de datos de préstamos, cuotas y pagos coherente con la operación del prestamista y con la estructura de datos de CrediSmart, documentando qué parte es real y qué parte es generada."),
  N("Diseñar y automatizar un proceso ETL que lleve los datos desde su origen hasta un modelo dimensional de tipo constelación en PostgreSQL, con reglas de limpieza trazables y reproducibles."),
  N("Realizar un análisis exploratorio que identifique los factores asociados al atraso y valide o descarte las hipótesis planteadas, incluida una revisión explícita del aporte de la zona y el perfil laboral."),
  N("Entrenar una regresión logística como modelo principal y compararla con un modelo no lineal y con líneas base, usando validación temporal y métricas apropiadas para clases desbalanceadas."),
  N("Conectar los puntajes a CrediSmart mediante un proceso automático que los publique y ordene la lista de cobros con las razones de cada puntaje."),
  N("Presentar los resultados en un tablero con indicadores, desempeño del modelo y recomendaciones de cobranza, y documentar las limitaciones."),
  H2("3.3 Metas de aceptación (fijadas antes de ver los resultados)"),
  B("**Meta estadística:** AUC-ROC de al menos 0.70 en el periodo de prueba, superando a la regla base."),
  B("**Meta operativa:** que el 30 % de las cuotas con mayor puntaje concentre al menos el 60 % de las cuotas que terminan en atraso."),
  P(`**Resultado:** ambas se cumplen (AUC ${f3(mf.auc_roc)}; ${pc(mf.ganancia_30)} de los atrasos en el 30 % superior). El detalle está en la sección 7.`),
];

const dicc = (titulo, filas) => tabla(titulo, ["Campo", "Tipo", "Descripción"], filas, [2600, 1500, 5260]);
const s4 = [
  H1("4. Dataset", true),
  H2("4.1 Fuente de los datos y por qué los generamos"),
  P("El negocio del cliente lleva cerca de un año operando y la mayor parte de ese tiempo su control fue en papel; el historial digital de CrediSmart es todavía muy pequeño para entrenar un modelo con rigor, y la base real contiene datos personales de terceros que no corresponde exponer en un repositorio académico. Por eso trabajamos con **datos generados**, como permite el enunciado, con tres fuentes:"),
  B("**Un generador propio en Python** (generador.py) que produce clientes, préstamos, cuotas y pagos siguiendo las reglas del motor de CrediSmart: interés plano, tasa semanal igual a la mensual entre cuatro y quincenal entre dos, cuotas cada 7 o 15 días o cada mes, y pagos aplicados a la cuota más vieja primero."),
  B("**Los parámetros del negocio** (tasa de atraso, rangos de montos, plazos, zonas y ocupaciones). No se recibieron a tiempo del prestamista, así que se usan valores iniciales razonables, marcados como SUPUESTO en config.yaml; cambiarlos no requiere tocar el código."),
  B("**El esquema operativo de CrediSmart**, para que campos y estados coincidan con los del sistema (ACTIVE, PAID_OFF, WRITTEN_OFF; CASH, TRANSFER, DEPOSIT; reversos como pagos negativos que apuntan al original). Gracias a eso, el mismo proceso ya se alimenta de la cartera real por la API (sección 5.5)."),
  H2("4.2 Cómo se genera"),
  P("El generador usa una **semilla fija** (2026): cualquiera que lo ejecute obtiene exactamente los mismos datos. Simula 18 meses, de mayo de 2025 al corte del 31 de octubre de 2026, con **400 clientes, 666 préstamos válidos, 6,647 cuotas y 6,262 pagos** después de la limpieza. Los préstamos van de L 3,000 a L 40,000 (mediana L 10,500), con pagos semanales (56 %), quincenales (29 %) o mensuales (15 %), de 4 a 23 cuotas y tasas de 3 % a 8 % mensual."),
  P("Cada cliente recibe un perfil laboral, una zona, un ciclo de ingreso y un rango de ingreso. La probabilidad de que una cuota se pague con más de siete días de atraso sale de una función logística que combina: perfil laboral; si la cuota vence justo **antes** o justo **después** del día de cobro; el peso de la cuota sobre el ingreso; la frecuencia; el fiador; los préstamos previos bien pagados; si la cuota anterior del cliente se atrasó; la temporada de diciembre y enero; una **disciplina de pago propia de cada cliente**, sorteada al azar, y ruido. La **zona no tiene efecto propio** (sí se relaciona con la ocupación), justamente para poner a prueba la hipótesis H5. El intercepto se calibró para que la tasa de atraso quede en el rango objetivo de 12 % a 20 %: resultó 16.6 %."),
  P("Conviene decirlo con franqueza: como los patrones los definimos nosotros, el modelo no descubre la realidad, sino que **recupera** las relaciones que sembramos. El resultado es una demostración del método y del flujo completo, no evidencia sobre clientes reales. Lo valioso es que el proceso queda listo para reentrenarse con datos auténticos."),
  H2("4.3 Suciedad introducida a propósito"),
  P("Un proceso de limpieza sin nada que limpiar no demuestra nada. El generador inyecta errores típicos en porcentajes configurables y **registra cuántos sembró** (data/sembrado.json), para comprobar al final cuántos detectó la limpieza:"),
  ...tabla("Errores sembrados por el generador", ["Error", "Dónde", "Cantidad sembrada"], [
    ["Filas duplicadas exactas", "Clientes / préstamos / cuotas / pagos", "8 / 13 / 133 / 128"],
    ["Valores nulos", "Zona, perfil laboral y ciclo de ingreso", "16 en cada columna"],
    ["Categorías escritas de formas distintas (tildes, abreviaturas, espacios)", "Zona, perfil y ciclo", "33"],
    ["Monto de capital negativo", "Préstamos", "2"],
    ["Pago con fecha anterior al desembolso", "Pagos", "38"],
    ["Pago registrado dos veces con otro número", "Pagos", "62"],
    ["Pago de un préstamo inexistente", "Pagos", "19"],
  ], [4300, 3160, 1900], { derecha: [2] }),
  H2("4.4 Estructura del conjunto de datos"),
  P("Los datos llegan como **cuatro CSV de origen** (clientes, préstamos, cuotas y pagos). Después del ETL se organizan en un **modelo dimensional de constelación** en PostgreSQL, con dos tablas de hechos (fact_cuota y fact_pago) que comparten tres dimensiones (cliente, préstamo y fecha). De ese modelo se deriva features_cuota, que alimenta el análisis y el modelo, y risk_scores, donde se publican los puntajes."),
  H2("4.5 Diccionario de datos"),
  ...dicc("dim_cliente (origen: clientes_raw)", [
    ["id_cliente", "Entero (PK)", "Identificador anónimo. No contiene nombre ni documento."],
    ["perfil_laboral", "Texto", "EMPLEADO_PLANILLA, EMPLEADO_PUBLICO, COMERCIANTE, AGRICULTOR_JORNALERO, TRANSPORTE_SERVICIOS o NO_REPORTADO."],
    ["ciclo_ingreso", "Texto", "SEMANAL, QUINCENAL, MENSUAL, VARIABLE o NO_REPORTADO."],
    ["rango_ingreso", "Texto", "BAJO, MEDIO o ALTO (no se guarda el valor exacto)."],
    ["zona", "Texto", "SAN_NICOLAS, SANTA_ROSA, SANTA_RITA, COPAN_RUINAS, OTRA_ZONA o NO_REPORTADO."],
    ["fecha_alta", "Fecha", "Desembolso de su primer préstamo."]]),
  ...dicc("dim_prestamo (origen: prestamos_raw)", [
    ["id_prestamo / codigo", "Entero (PK) / texto", "Identificador y código visible (PR-0001), como en CrediSmart."],
    ["id_cliente", "Entero (FK)", "Cliente que recibió el préstamo."],
    ["fecha_desembolso", "Fecha", "Día en que se entregó el dinero."],
    ["monto_capital / total_a_pagar", "Decimal (12,2)", "Monto prestado y capital más interés total, en lempiras (CrediSmart guarda centavos; el adaptador convierte)."],
    ["tasa_mensual_pct", "Decimal", "Tasa de interés como porcentaje mensual."],
    ["frecuencia_pago", "Texto", "WEEKLY, BIWEEKLY o MONTHLY, igual que en CrediSmart."],
    ["num_cuotas / metodo_interes", "Entero / texto", "Cuotas del plan y método (FLAT en los datos generados)."],
    ["tiene_fiador", "Booleano", "Si el préstamo tiene fiador."],
    ["numero_prestamo_cliente", "Entero", "Posición del préstamo en la historia del cliente (1 es el primero)."],
    ["estado / fecha_cierre", "Texto / fecha", "ACTIVE, PAID_OFF, WRITTEN_OFF o CANCELLED al cierre de los datos. Nunca se usa como variable: contiene el desenlace."],
    ["es_atipico", "Booleano", "Monto sobre 1.5 × IQR de su frecuencia: se conserva y se marca."]]),
  ...dicc("dim_fecha (generada por el ETL)", [
    ["id_fecha", "Entero (PK)", "Fecha en formato AAAAMMDD."], ["fecha, anio, mes, dia", "Fecha / enteros", "Fecha calendario y sus partes."],
    ["dia_semana", "Entero", "1 lunes a 7 domingo."], ["quincena", "Entero", "1 si el día es del 1 al 15; 2 si es del 16 en adelante."],
    ["semana_del_mes", "Entero", "Semana dentro del mes (1 a 5)."], ["es_fin_de_mes", "Booleano", "Verdadero en los últimos tres días del mes."]]),
  ...dicc("fact_cuota (origen: cuotas_raw). Una fila por cuota programada", [
    ["id_cuota", "Entero (PK)", "Llave sustituta; la llave natural es (id_prestamo, numero_cuota), como en CrediSmart."],
    ["id_prestamo / id_cliente", "Entero (FK)", "Préstamo y cliente (repetido para facilitar consultas)."],
    ["numero_cuota", "Entero", "Posición dentro del plan."], ["id_fecha_vencimiento", "Entero (FK)", "Vencimiento (dim_fecha)."],
    ["monto_cuota", "Decimal", "Capital más interés de la cuota."],
    ["fecha_pago_completo", "Fecha", "Día en que quedó saldada, reconstruido por el ETL repartiendo los pagos a la cuota más vieja primero. Nulo si sigue pendiente."],
    ["dias_atraso", "Entero", "Días entre el vencimiento y el pago completo."],
    ["atraso_7d", "Booleano", "Variable objetivo. Nula si todavía no es observable."]]),
  ...dicc("fact_pago (origen: pagos_raw). Una fila por pago recibido", [
    ["id_pago", "Entero (PK)", "Identificador del pago."], ["id_prestamo", "Entero (FK)", "Préstamo al que se aplicó."],
    ["id_cuota", "Entero (FK)", "Cuota que recibió la mayor parte del pago."], ["id_fecha_pago", "Entero (FK)", "Fecha del pago (dim_fecha)."],
    ["monto_pagado", "Decimal", "Monto recibido (negativo si es un reverso)."], ["medio_pago", "Texto", "CASH, TRANSFER o DEPOSIT, como en CrediSmart."],
    ["estado_pago", "Texto", "REGISTRADO, REVERSADO (el original anulado) o REVERSO (el movimiento que lo anula). Solo REGISTRADO cuenta para el atraso."]]),
  ...tabla("features_cuota (derivada). Variables calculadas con lo que se sabía tres días antes del vencimiento", ["Variables", "Tipo", "Descripción"], [
    ["monto_cuota, tasa_mensual_pct, frecuencia_pago, num_cuotas", "Numérico / categórico", "Condiciones del préstamo y de la cuota."],
    ["proporcion_avance", "Decimal", "numero_cuota ÷ num_cuotas."], ["tiene_fiador", "Booleano", "Presencia de fiador."],
    ["perfil_laboral, ciclo_ingreso, rango_ingreso, zona", "Categórico", "Características del cliente. Zona y perfil se someten a la revisión de equidad (sección 6.5)."],
    ["quincena, es_fin_de_mes, vence_dic_ene", "Entero / booleano", "Momento del mes y temporada."],
    ["cuota_en_semana_de_pago / vence_antes_de_cobro", "Booleano", "Vence 0 a 3 días después del día de cobro típico / 1 a 4 días antes del siguiente."],
    ["carga_relativa", "Decimal", "Cuota mensualizada ÷ ingreso medio de su rango (L 8,000; 15,000; 30,000)."],
    ["antiguedad_cliente_meses, prestamos_pagados_previos", "Entero", "Relación con el negocio al corte."],
    ["cuotas_previas_total, prop_cuotas_a_tiempo, atrasos_7d_previos, dias_atraso_promedio_previo", "Entero / decimal", "Historial del cliente, visto como estaba el día del corte."],
    ["dias_atraso_ultima_cuota, cuota_anterior_pendiente", "Entero / booleano", "Atraso de la cuota anterior hasta el corte y si seguía sin pagar."],
    ["guia_riesgo", "Texto", "Nivel que la Guía de riesgo de CrediSmart le daba al cliente ese día (solo para comparar; no es variable del modelo)."],
  ], [3500, 1600, 4260]),
  nota("Se dejan fuera, de manera deliberada, sexo, edad, religión y cualquier variable que pueda ser discriminatoria: la misma regla que aplica el motor de precalificación de CrediSmart."),
];

const s5 = [
  H1("5. Proceso de ciencia de datos", true),
  H2("5.1 Visión general y orquestación"),
  P("El proceso sigue la lógica por capas de la arquitectura de plataformas de datos: origen → staging → limpieza → modelo dimensional → variables → modelo → puntajes. Todo se ejecuta con un solo comando (python -m credismart_datos.pipeline) que corre seis pasos en orden (generar, etl, features, modelo, valor, puntuar), **registra cada paso** en salidas/pipeline.log, **reintenta** el que falle y es **idempotente**: con la misma semilla, dos corridas dejan exactamente los mismos resultados. La corrida completa tarda menos de un minuto."),
  P("Herramientas: Python con pandas y numpy para transformar, scikit-learn para modelar, SciPy y statsmodels para las pruebas estadísticas, matplotlib para las gráficas, PostgreSQL para el almacenamiento analítico con SQL escrito a mano, y Jupyter para los cuadernos. La base analítica es **independiente** de la operativa de CrediSmart: el componente solo lee del sistema con una clave de solo lectura y nunca escribe en sus tablas de negocio."),
  H2("5.2 ETL: extracción, transformación y carga"),
  P("**Extracción.** Está diseñada como un adaptador. Hoy tiene dos: uno lee los CSV del generador y otro (credismart.py) lee la API de CrediSmart y produce los mismos cuatro CSV. El resto del proceso no cambia. Cada corrida guarda una copia intacta de los archivos de origen con la fecha, para auditar o repetir cualquier corrida."),
  P("**Transformación.** Estandarización de tipos y categorías, la limpieza de la sección 5.3, la reconstrucción de la fecha en que cada cuota quedó saldada (los pagos se reparten a la cuota más vieja primero, como hace CrediSmart), el cálculo de días de atraso y de la variable objetivo, la dimensión de fechas y las variables por cuota. En este último paso se cuida la fuga de información: el historial de un cliente se mira **como estaba el día del corte**. Una cuota anterior que venció hace cuatro días y sigue sin pagarse todavía no cuenta como \"atrasada más de siete días\", porque ese día aún no se sabía."),
  P("**Carga.** Primero a un esquema staging (copia fiel en texto) y luego al esquema dwh, todo en **una sola transacción**: o se carga todo o nada, y volver a correrla deja el mismo resultado. El modelo es una **constelación** con fact_cuota y fact_pago, que comparten las dimensiones de cliente, préstamo y fecha: conviven dos procesos con granos distintos (la programación de cuotas y el registro de pagos). Se descartó el copo de nieve porque las dimensiones son pequeñas y normalizarlas solo añadiría uniones (Kimball y Ross, 2013). La carga incremental queda como mejora para cuando el volumen lo justifique."),
  H2("5.3 Limpieza de datos"),
  P("La limpieza aplica reglas explícitas y registra todo lo que descarta en **dwh.rechazos**, con el motivo. Nada se elimina en silencio: es la V de veracidad del big data; si entran datos malos, salen decisiones malas."),
  ...tabla("Reglas de limpieza", ["Problema", "Cómo se detecta", "Tratamiento"], [
    ["Registros duplicados", "Llave natural repetida (cliente; préstamo; préstamo y número de cuota; pago)", "Se conserva el primero; el resto va a rechazos"],
    ["Nulos en zona, perfil o ciclo", "Conteo de nulos por columna", "Categoría NO_REPORTADO; no se imputa por la moda para no inventar información"],
    ["Categorías inconsistentes", "Valores únicos por columna", "Mayúsculas, sin tildes ni espacios, y catálogo de equivalencias (Sta. Rosa → SANTA_ROSA)"],
    ["Pago anterior al desembolso", "Comparación de fechas", "Se rechaza y se anota el motivo"],
    ["Montos negativos o atípicos", "Regla de negocio y 1.5 × IQR por frecuencia", "Negativos se rechazan; atípicos válidos se conservan y se marcan (36)"],
    ["Pagos dobles y reversos", "Mismo préstamo, monto y fecha; o reverso que apunta a otro pago", "Dobles se rechazan; reversado y reverso se excluyen del cálculo de atraso"],
    ["Integridad referencial rota", "Llaves foráneas sin correspondencia", "Se rechazan y se reportan"],
    ["Cuotas sin resultado observable", "Vencimiento a menos de 8 días del corte", "Fuera del entrenamiento; se conservan para calificar"],
  ], [2500, 3300, 3560]),
  P("**Resultados de la limpieza.** De 6,530 pagos de origen pasaron 6,262; de 6,797 cuotas, 6,647; de 681 préstamos, 666; y de 408 clientes, 400. En total hubo **441 rechazos**. Como sabíamos qué se había sembrado, se puede verificar el proceso:"),
  ...tabla("Errores sembrados contra detectados", ["Error", "Sembrado", "Detectado"], [
    ["Clientes / préstamos / cuotas duplicados", "8 / 13 / 133", "8 / 13 / 133"], ["Pagos duplicados (misma fila)", "128", "128"],
    ["Nulos en zona / perfil / ciclo", "16 / 16 / 16", "16 / 16 / 16"], ["Categorías mal escritas", "33", "33"],
    ["Préstamos con monto negativo", "2", "2"], ["Pagos anteriores al desembolso", "38", "38"],
    ["Pagos registrados dos veces", "62", "64 (2 falsos positivos)"], ["Pagos de préstamos inexistentes", "19", "19"],
  ], [5160, 2000, 2200], { derecha: [1, 2] }),
  P("La limpieza encontró todos los errores sembrados. Marcó **dos pagos legítimos** como dobles porque coincidieron en préstamo, monto y fecha con otro pago: es el costo de la regla, y se reporta. Las cuatro medidas de calidad quedan así: completitud de 96.1 % en zona, perfil y ciclo (el resto, NO_REPORTADO); unicidad sin duplicados restantes; validez de 95.9 % a 98.0 % de las filas según la tabla; y consistencia de 100 % en llaves foráneas."),
  P("**¿Qué tanto importa limpiar?** Se comparó la variable objetivo contra la verdad que conoce el generador en las 6,008 cuotas con resultado observable. **Sin limpiar, 241 etiquetas (4.0 %) quedan mal**: 72 de ellas son atrasos reales que parecían pagados a tiempo, porque un pago duplicado o doble \"pagaba\" la cuota antes de tiempo. **Con limpieza, quedan mal 92 (1.5 %)**, y 90 de esas 92 vienen de los 38 pagos con fecha imposible: eran pagos reales con la fecha mal digitada y, al rechazarlos, sus cuotas parecen impagas. Esto sugiere una mejora concreta: poner esos pagos en cuarentena para que una persona corrija la fecha, en lugar de rechazarlos."),
  H2("5.4 Análisis exploratorio (EDA)"),
  P("El EDA se hizo sobre el modelo dimensional ya limpio (cuaderno 01_eda.ipynb). Para no sesgar el modelo, **las relaciones con la variable objetivo se exploraron solo con el periodo de entrenamiento** (3,670 cuotas, mayo 2025 – abril 2026); las 2,338 cuotas de prueba quedaron intactas. Con miles de cuotas casi todo resulta \"significativo\", por eso se reporta el **tamaño del efecto** (V de Cramér, AUC de cada variable por sí sola) además del valor p."),
  P("**Forma de los datos y variable objetivo.** El 16.6 % de las cuotas observables terminó con más de siete días de atraso (17.6 % en entrenamiento y 15.2 % en prueba). La tasa sube en diciembre y enero (20.4 % y 21.4 %) y las cuotas que vencen a fin de mes en esa temporada llegan a 32.9 %. La distribución de días de atraso tiene una cola larga: la mayoría paga a tiempo o con pocos días, y una minoría se va a semanas."),
  ...fig("eda_objetivo.png", "Tasa mensual de atraso de más de 7 días (izquierda) y distribución de los días de atraso al quedar pagada la cuota (derecha, escala logarítmica)."),
  P(`**H1. Los clientes con ingreso variable se atrasan más. Confirmada, con efecto pequeño.** Agricultor o jornalero ${pc(t(e.H1.tasas, "AGRICULTOR_JORNALERO"))}, comerciante ${pc(t(e.H1.tasas, "COMERCIANTE"))} y transporte ${pc(t(e.H1.tasas, "TRANSPORTE_SERVICIOS"))}, contra empleado de planilla ${pc(t(e.H1.tasas, "EMPLEADO_PLANILLA"))} y público ${pc(t(e.H1.tasas, "EMPLEADO_PUBLICO"))} (χ² = ${e.H1.prueba.chi2}, 5 gl, p < 0.001, V de Cramér = ${e.H1.prueba.v_cramer}). Sin embargo, cuando el historial y el ciclo de ingreso ya están en el modelo, el perfil deja de aportar (prueba de razón de verosimilitudes, p = 0.104).`),
  ...fig("h1_perfil.png", "H1. Atraso de más de 7 días por perfil laboral (periodo de entrenamiento).", 5.2),
  P(`**H2. Las cuotas que vencen antes del día de cobro se atrasan más. Confirmada.** Si la cuota vence de 1 a 4 días antes del día de cobro del cliente, el ${pc(t(e.H2.tasas, "Vence 1-4 días antes del cobro"))} se atrasa; si vence de 0 a 3 días después, solo el ${pc(t(e.H2.tasas, "Vence 0-3 días después del cobro"))} (χ² = ${e.H2.prueba.chi2}, 2 gl, p < 0.001, V = ${e.H2.prueba.v_cramer}). Es el hallazgo más accionable: alinear la fecha de pago con el día de cobro del cliente es una decisión que el prestamista toma al armar el plan.`),
  ...fig("h2_dia_de_cobro.png", "H2. Atraso según cuándo vence la cuota frente al día de cobro del cliente.", 5.2),
  P(`**H3. El historial es la variable que mejor separa. Confirmada.** Cuando la cuota anterior del cliente seguía sin pagar al corte, el ${pc(t(e.H3.tasas, "Cuota anterior sin pagar"))} de las cuotas se atrasa, contra ${pc(t(e.H3.tasas, "Cuota anterior pagada"))} cuando estaba pagada. Por sí sola, esa variable tiene un AUC de 0.808 (U de Mann-Whitney, p < 0.001), seguida de los días de atraso de la cuota anterior (0.798), la proporción de cuotas pagadas a tiempo (0.784) y el atraso promedio previo (0.774). Un cliente con un atraso previo de más de siete días pasa de 9.7 % a 31.0 % de probabilidad de volver a atrasarse.`),
  ...fig("h3_historial.png", "H3. Atraso según los atrasos previos del cliente (izquierda) y según si la cuota anterior seguía sin pagar al corte (derecha)."),
  P(`**H4. Cuotas de mayor valor y pago semanal. Parcialmente confirmada.** El monto de la cuota por sí solo no separa (AUC 0.506): lo que pesa es la cuota **frente al ingreso**. Del cuartil de menor carga al de mayor carga, el atraso sube de ${pc(t(e.H4.carga, "Q1 (baja)"))} a ${pc(t(e.H4.carga, "Q4 (alta)"))}, y el patrón se repite dentro de cada rango de ingreso. Los préstamos semanales se atrasan más (${pc(t(e.H4.frecuencia, "WEEKLY"))}) que los quincenales (${pc(t(e.H4.frecuencia, "BIWEEKLY"))}) y los mensuales (${pc(t(e.H4.frecuencia, "MONTHLY"))}); χ² = ${e.H4.prueba_frecuencia.chi2}, V = ${e.H4.prueba_frecuencia.v_cramer}.`),
  ...fig("h4_carga_y_frecuencia.png", "H4. Atraso según el peso de la cuota sobre el ingreso dentro de cada rango (izquierda) y por frecuencia de pago (derecha)."),
  P(`**H5. La zona no aporta una vez controlados perfil e historial. Confirmada en lo que importa, con una lección.** Sin controlar, Santa Rita (${pc(t(e.H5.tasas, "SANTA_RITA"))}) y Otra zona (${pc(t(e.H5.tasas, "OTRA_ZONA"))}) se atrasan más que San Nicolás (${pc(t(e.H5.tasas, "SAN_NICOLAS"))}). Al controlar por perfil, ciclo, rango e historial, la zona todavía sale \"significativa\" en entrenamiento (razón de verosimilitudes ${e.H5.lr_controlado.estadistico}, 5 gl, p = ${e.H5.lr_controlado.p.toFixed(3)}; con errores agrupados por cliente, p = ${e.H5.wald_agrupado_cliente.p.toFixed(3)}). Pero **no generaliza**: en el periodo de prueba Santa Rita tuvo apenas 9.1 % de atraso, y quitar la zona **mejora** el AUC del modelo. Como sabemos que el generador no le dio efecto propio a la zona, esa \"significancia\" es ruido de unos pocos clientes por zona. Con datos reales, una zona que parece riesgosa puede reflejar a tres o cuatro personas y no al lugar: excluirla evita castigar a alguien por dónde vive.`),
  ...fig("h5_zona.png", "H5. Atraso por zona sin controlar otras variables (periodo de entrenamiento).", 5.2),
  P("**Correlaciones y multicolinealidad.** Las variables de historial están correlacionadas entre sí, como era de esperar. Se calculó el factor de inflación de la varianza (VIF) y se eliminó de forma iterativa la variable con VIF mayor o igual a 10: salió **numero_prestamo_cliente (VIF 22.4)**, que ya está explicada por la antigüedad y los préstamos pagados. Las demás quedaron por debajo de 8.5."),
  P("**Conclusiones del EDA para el modelo.** Entran el historial al corte, el momento de la cuota frente al día de cobro, la carga relativa, la frecuencia y la temporada. Zona y perfil laboral se someten a la revisión de equidad de la sección 6.5. numero_prestamo_cliente sale por multicolinealidad. El monto absoluto se conserva, pero no se usa como razón visible."),
  H2("5.5 Conexión con CrediSmart"),
  P("El valor del componente está en que el prestamista lo use sin salir de su sistema. La conexión quedó así:"),
  B("**Lectura por la API oficial de solo lectura.** El adaptador credismart.py usa una clave cs_live_… creada por el dueño en CrediSmart, lee /api/v1/integration/loans y /borrowers, respeta el límite de 60 peticiones por minuto y convierte la respuesta (centavos a lempiras, identificadores, reversos) a los mismos cuatro CSV de origen. Así cumple la promesa del avance de usar un acceso de solo lectura, sin credenciales de la base y sin escribir nada en el sistema."),
  B("**El mismo proceso y el mismo modelo.** Sobre esos datos se aplican la misma limpieza, las mismas variables al corte y el modelo. Como CrediSmart todavía no guarda perfil laboral, ciclo de ingreso ni zona, se usa la variante del modelo entrenada solo con historial y condiciones del préstamo (AUC 0.840 en prueba)."),
  B("**Publicación.** Los puntajes se escriben en dwh.risk_scores (identificador de la cuota, fecha, probabilidad, nivel, tres razones y versión del modelo) y en una agenda en CSV que alimenta el tablero. La versión del modelo en cada fila permite explicar, meses después, por qué una cuota estuvo en riesgo alto."),
  B("**Modelo exportable.** La regresión logística se exporta además como JSON (coeficientes, medias, escalas y cortes de nivel) para que CrediSmart la aplique con una función pura en su dominio de TypeScript, sin Python en producción (sección 11)."),
  P("Prueba con la cartera de ejemplo de CrediSmart (escenario de db:reiniciar), reproducida en un archivo con el mismo formato que entrega la API (data/credismart_demo.json) y calificada con fecha 8 de diciembre de 2026: la cuota 6 de Pedro Zelaya (PR-0002) sale con **76 %, nivel alto**, y la cuota 5 de Carlos Reyes (PR-0004) con **59 %, nivel alto**, aunque la Guía actual lo tiene en riesgo medio. En ambos casos, porque su cuota anterior lleva cuatro días sin pagarse. La cuota 2 de José Aguilar (PR-0006) sale con 9 %, nivel medio: es un cliente nuevo sin historial suficiente. La lectura en vivo del sistema publicado en Render no se ejecutó en esta entrega: se activa cuando el dueño crea la clave de solo lectura (ver el anexo)."),
];

const s6 = [
  H1("6. Modelos utilizados", true),
  H2("6.1 Tipo de problema"),
  P("Aprendizaje supervisado: **clasificación binaria con salida probabilística**. Para cada cuota próxima a vencer se estima la probabilidad de que termine con más de siete días de atraso. No basta un sí o un no: se necesita un número que ordene las cuotas de mayor a menor riesgo y permita elegir cuántas atender según la capacidad de contacto del prestamista."),
  H2("6.2 Algoritmos seleccionados"),
  P("**Modelo principal: regresión logística con regularización L2** (Hosmer, Lemeshow y Sturdivant, 2013). Es explicable: cada coeficiente se traduce en un cociente de probabilidades que se puede decir en voz alta, algo indispensable cuando el usuario es un prestamista sin formación técnica y el sistema debe mostrar las razones de cada puntaje. Funciona bien con volúmenes moderados y produce probabilidades bien calibradas. Conecta con la regresión y la estadística inferencial de Ciencia de Datos I."),
  P("**Comparación: bosque aleatorio** (Breiman, 2001), que captura interacciones sin especificarlas. No se propone como modelo final: sirve para medir cuánto se pierde al elegir un modelo explicable."),
  P("**Líneas base (lo que se puede hacer sin modelo):**"),
  B("**Guía de riesgo actual de CrediSmart:** réplica fiel en Python de las reglas del sistema (packages/domain/src/risk-assessment.ts), evaluada para cada cliente el día del corte. Representa al **proyecto original** y es la comparación que mide el valor agregado."),
  B("**Intuición del prestamista:** \"si se atrasó en la cuota anterior, se va a atrasar\" (los días de atraso de la cuota anterior al corte)."),
  B("**Tasa histórica por perfil laboral:** la regla base propuesta en el avance."),
  H2("6.3 Preparación y validación"),
  P("Las variables numéricas con cola larga (montos y días de atraso) se transforman con logaritmo; todas las numéricas se estandarizan y los nulos se imputan con la mediana; las categóricas se codifican en variables indicadoras con una categoría de referencia. **Todas estas transformaciones se ajustan solo con los datos de entrenamiento**, dentro de un Pipeline de scikit-learn (Pedregosa et al., 2011)."),
  P("**Validación temporal, no aleatoria.** Se entrena con los primeros doce meses (vencimientos de mayo 2025 a abril 2026; 3,670 cuotas, 17.6 % de atraso) y se evalúa con los seis siguientes (mayo a octubre 2026; 2,338 cuotas, 15.2 %), como en el uso real: el modelo siempre predice el futuro con datos del pasado. Dentro del entrenamiento, el hiperparámetro de regularización se eligió con **validación cruzada por bloques de tiempo** (cinco cortes sucesivos): C = 0.03 (AUC de validación 0.847). Para el bosque, el tamaño mínimo de hoja resultó 40."),
  P("**Sin pesos de clase.** El avance proponía ponderar las clases. Se probó y se descartó: no mejora el ordenamiento (AUC 0.843) y descalibra las probabilidades (Brier de 0.122 contra 0.084), cuando el objetivo es que un 30 % predicho signifique cerca de 30 % real. El desbalance se maneja con las métricas, no con pesos."),
  H2("6.4 Métricas"),
  P("AUC-ROC; AUC de precisión-recuperación (más informativa con clases desbalanceadas); puntuación de Brier y curva de calibración; precisión y sensibilidad en el punto de operación; y **ganancia acumulada**: qué porcentaje de los atrasos se captura contactando al 10 %, 20 % o 30 % de las cuotas con mayor puntaje. Esta última traduce el modelo al lenguaje del negocio. Los intervalos de confianza del 95 % se calcularon con **bootstrap remuestreando clientes** (1,000 repeticiones; Efron y Tibshirani, 1993), porque las cuotas de un mismo cliente no son independientes."),
  P(`**Niveles de riesgo.** El 20 % superior se clasifica como **alto**, el siguiente 30 % como **medio** y el resto como **bajo**. Como a la cartera de un prestamista le vencen pocas cuotas por día, un percentil diario no tendría sentido; por eso esos porcentajes se convirtieron en **cortes fijos de probabilidad** sacados del periodo de prueba: alto ≥ ${f3(op.corte_alto)} y medio ≥ ${f3(op.corte_medio)}. Se guardan con la versión del modelo.`),
  H2("6.5 Equidad y explicabilidad"),
  P("El modelo se entrenó con y sin zona, y con y sin perfil laboral. La regla, fijada en el avance antes de ver resultados: si quitar una variable cambia el AUC en menos de 0.005, se excluye. Se entrenó además una variante **solo con historial y condiciones del préstamo**, que es lo que CrediSmart puede calcular hoy. Para cada puntaje se muestran **las tres variables que más empujaron el riesgo hacia arriba** (coeficiente por valor estandarizado), traducidas a frases que el prestamista entiende, como \"tiene la cuota anterior sin pagar\" o \"vence justo antes de su día de cobro\". Solo se usan como razones las variables comprensibles y accionables."),
  H2("6.6 Cambios respecto al avance"),
  P("El avance se comprometió a registrar con su motivo cualquier cambio en las decisiones de diseño:"),
  ...tabla("Cambios respecto al avance y su motivo", ["Aspecto", "Avance", "Final y motivo"], [
    ["Líneas base", "Tasa por perfil laboral", "Se agregan la Guía de riesgo de CrediSmart y la intuición del prestamista: medir el valor contra lo que el sistema ya hace."],
    ["Pesos de clase", "Ponderación de clases", "Sin pesos: no mejoran el AUC y descalibran las probabilidades (Brier 0.122 contra 0.084)."],
    ["Niveles", "Percentiles de las cuotas del día", "Cortes fijos de probabilidad: pocas cuotas vencen por día en una cartera real."],
    ["Lectura de CrediSmart", "Usuario de base de datos de solo lectura", "API oficial de solo lectura con clave cs_live_: sin credenciales de la base."],
    ["Estados y medios de pago", "ACTIVO, CANCELADO, EN_MORA; EFECTIVO, TRANSFERENCIA", "ACTIVE, PAID_OFF, WRITTEN_OFF; CASH, TRANSFER, DEPOSIT: los de CrediSmart (allí CANCELLED es anulado, no pagado)."],
    ["Tablero", "Power BI", "Tablero web autocontenido: corre en cualquier navegador, vive en el repositorio y muestra el puntaje por cuota. Las tablas dwh también quedan en CSV para Power BI."],
    ["Variable eliminada", "—", "numero_prestamo_cliente, por multicolinealidad (VIF 22.4)."],
  ], [1800, 2700, 4860]),
];

const s7 = [
  H1("7. Resultados y métricas", true),
  P("Todas las cifras son del **periodo de prueba** (2,338 cuotas de mayo a octubre de 2026), que el modelo nunca vio durante el entrenamiento."),
  ...tabla("Desempeño frente a las líneas base (periodo de prueba)", ["Método", "AUC-ROC (IC 95 %)", "AUC-PR", "Captura 10 %", "Captura 30 %", "Brier"], [
    ["**Regresión logística (final)**", `**${f3(mf.auc_roc)}** (${f3(ic["Regresión logística"].auc_roc[0])}–${f3(ic["Regresión logística"].auc_roc[1])})`, f3(mf.auc_pr), pc(mf.ganancia_10), pc(mf.ganancia_30), f3(mf.brier)],
    ["Bosque aleatorio", `${f3(mp["Bosque aleatorio"].auc_roc)} (${f3(ic["Bosque aleatorio"].auc_roc[0])}–${f3(ic["Bosque aleatorio"].auc_roc[1])})`, f3(mp["Bosque aleatorio"].auc_pr), pc(mp["Bosque aleatorio"].ganancia_10), pc(mp["Bosque aleatorio"].ganancia_30), f3(mp["Bosque aleatorio"].brier)],
    ["Intuición: cuota anterior", `${f3(mp["Intuición: atraso de la cuota anterior"].auc_roc)} (${f3(ic["Intuición: atraso de la cuota anterior"].auc_roc[0])}–${f3(ic["Intuición: atraso de la cuota anterior"].auc_roc[1])})`, f3(mp["Intuición: atraso de la cuota anterior"].auc_pr), pc(mp["Intuición: atraso de la cuota anterior"].ganancia_10), pc(mp["Intuición: atraso de la cuota anterior"].ganancia_30), "—"],
    ["Guía de riesgo actual (CrediSmart)", `${f3(mp["Guía de riesgo actual (CrediSmart)"].auc_roc)} (${f3(ic["Guía de riesgo actual (CrediSmart)"].auc_roc[0])}–${f3(ic["Guía de riesgo actual (CrediSmart)"].auc_roc[1])})`, f3(mp["Guía de riesgo actual (CrediSmart)"].auc_pr), pc(mp["Guía de riesgo actual (CrediSmart)"].ganancia_10), pc(mp["Guía de riesgo actual (CrediSmart)"].ganancia_30), "—"],
    ["Tasa por perfil laboral", `${f3(mp["Tasa por perfil laboral"].auc_roc)} (${f3(ic["Tasa por perfil laboral"].auc_roc[0])}–${f3(ic["Tasa por perfil laboral"].auc_roc[1])})`, f3(mp["Tasa por perfil laboral"].auc_pr), pc(mp["Tasa por perfil laboral"].ganancia_10), pc(mp["Tasa por perfil laboral"].ganancia_30), f3(mp["Tasa por perfil laboral"].brier)],
  ], [2900, 1900, 900, 1220, 1220, 1220], { derecha: [1, 2, 3, 4, 5] }),
  P(`**Metas.** AUC de ${f3(mf.auc_roc)} contra la meta de 0.70, superando a todas las líneas base; y ${pc(mf.ganancia_30)} de los atrasos en el 30 % superior contra la meta de 60 %. **Ambas metas se cumplen.**`),
  P(`**Contra la Guía actual de CrediSmart** el modelo gana **+${f3(dv["Guía de riesgo actual (CrediSmart)"].diferencia_auc)} de AUC** (IC 95 % de ${f3(dv["Guía de riesgo actual (CrediSmart)"].ic95[0])} a ${f3(dv["Guía de riesgo actual (CrediSmart)"].ic95[1])}; mejor en el 100 % de las repeticiones del bootstrap) y captura ${((mf.ganancia_30 - mp["Guía de riesgo actual (CrediSmart)"].ganancia_30) * 100).toFixed(0)} puntos más de atrasos con la misma capacidad de contacto. **Contra el bosque aleatorio** no hay diferencia significativa (${f3(dv["Bosque aleatorio"].diferencia_auc)}, IC de ${f3(dv["Bosque aleatorio"].ic95[0])} a ${f3(dv["Bosque aleatorio"].ic95[1])}): el modelo explicable no sacrifica desempeño, así que queda justificado.`),
  P(`**Un hallazgo honesto.** La regla de la intuición (días de atraso de la cuota anterior) es una base fuerte: al 30 % de contactos captura ${pc(mp["Intuición: atraso de la cuota anterior"].ganancia_30)}, prácticamente igual que el modelo. La ventaja del modelo está en tres lugares: el **primer 10 %** de la agenda (${pc(mf.ganancia_10)} de los atrasos contra ${pc(mp["Intuición: atraso de la cuota anterior"].ganancia_10)}), el ordenamiento global (+${f3(dv["Intuición: atraso de la cuota anterior"].diferencia_auc)} de AUC, IC de ${f3(dv["Intuición: atraso de la cuota anterior"].ic95[0])} a ${f3(dv["Intuición: atraso de la cuota anterior"].ic95[1])}) y en que distingue entre las cuotas de clientes que no venían atrasados, donde la regla no puede ordenar. Además entrega probabilidades calibradas con sus razones. Si un prestamista no quisiera un modelo, esa regla ya sería una gran mejora sobre la Guía actual; el modelo la formaliza, la mide y la supera donde importa.`),
  ...fig("modelo_ganancia.png", "Ganancia acumulada en el periodo de prueba: porcentaje de los atrasos que se alcanzan contactando un porcentaje de las cuotas, de mayor a menor riesgo."),
  ...fig("modelo_roc_pr.png", "Curvas ROC (AUC en la leyenda) y de precisión-recuperación del modelo y las líneas base."),
  P(`**Calibración.** Las probabilidades de la regresión logística coinciden con lo observado en cada decil (por ejemplo, el decil más alto predice ${pc(r.calibracion["Regresión logística"][9].predicho)} y se atrasó el ${pc(r.calibracion["Regresión logística"][9].observado)}). Con pesos de clase, el modelo exagera el riesgo en todos los deciles.`),
  ...fig("modelo_calibracion.png", "Calibración por deciles: probabilidad predicha contra atraso observado.", 4.2),
  P(`**Punto de operación.** En el nivel **alto** (20 % de las cuotas) se atrasa el **${pc(op.precision_alto)}**, frente al 15.2 % general: ${(op.precision_alto / r.datos.prueba.tasa_atraso).toFixed(1)} veces más. Ese nivel contiene el ${pc(op.sensibilidad_alto)} de todos los atrasos (${op.matriz_alto.vp} de ${op.matriz_alto.vp + op.matriz_alto.fn}). En el nivel medio se atrasa el ${pc(op.tasa_por_nivel.MEDIO)} y en el bajo el ${pc(op.tasa_por_nivel.BAJO)}. Un falso positivo cuesta una llamada o un mensaje; un falso negativo, una cuota que se atrasa sin aviso. Por eso conviene un nivel alto amplio.`),
  ...tabla("Matriz de confusión del nivel alto (periodo de prueba)", ["", "Marcada como alto", "No marcada"], [
    ["Se atrasó más de 7 días", String(op.matriz_alto.vp), String(op.matriz_alto.fn)], ["Pagó a tiempo o con 7 días o menos", String(op.matriz_alto.fp), String(op.matriz_alto.vn)],
  ], [3960, 2700, 2700], { derecha: [1, 2] }),
  P("**Qué aprendió el modelo.** El factor más fuerte es tener **la cuota anterior sin pagar** al corte (cociente de probabilidades 2.39 por desviación estándar), seguido de la carga de la cuota sobre el ingreso (1.36), los días de atraso de la cuota anterior (1.24) y los atrasos previos (1.17). Reducen el riesgo que la cuota venza en los días siguientes al cobro del cliente (0.79), la antigüedad con el negocio (0.86) y tener fiador (0.89). El bosque aleatorio coincide en el orden de importancia: cuota anterior pendiente, días de atraso de la cuota anterior y proporción de cuotas a tiempo."),
  ...fig("modelo_explicabilidad.png", "Cocientes de probabilidades de la regresión logística (izquierda) e importancia de variables del bosque aleatorio (derecha)."),
  P(`**Equidad.** Con todas las variables el AUC es ${f3(r.equidad["Completo"].auc_roc)}; sin zona, ${f3(r.equidad["Sin zona"].auc_roc)}; sin zona ni perfil laboral, ${f3(r.equidad["Sin zona ni perfil laboral"].auc_roc)}. Quitar cada una **mejora** ligeramente el resultado, así que, según la regla fijada, **zona y perfil laboral quedan fuera del modelo final**. Aun así, el modelo marca más a los grupos que realmente se atrasan más (por ejemplo, 25.5 % de las cuotas de agricultores y jornaleros quedan en nivel alto, con 20.0 % de atraso real; 6.5 % de las de planilla, con 4.7 % real), porque lo hace a través del historial y del ciclo de ingreso, no de la ocupación. El ciclo de ingreso está relacionado con el perfil; se conserva porque describe cuándo tiene dinero el cliente, que es lo que se busca, pero se documenta como posible variable sustituta. La variante **solo historial** obtuvo ${f3(r.equidad["Solo historial y préstamo (lo que CrediSmart guarda hoy)"].auc_roc)}: con lo que CrediSmart ya guarda se pierde muy poco.`),
];

const s8 = [
  H1("8. Decisiones que se pueden tomar"), (lista = 2, null),
  P("El componente cambia decisiones concretas del prestamista, todas bajo su control:"),
  N("**A quién contactar primero cada día.** La agenda ordena las cuotas que vencen en los próximos días por probabilidad, con una acción sugerida por nivel: **alto**, llamar hoy y, si no confirma, visitar antes del vencimiento; **medio**, recordatorio por WhatsApp un día antes; **bajo**, recordatorio normal el día del vencimiento."),
  N("**Cuántos contactos hacer.** Con la curva de ganancia, el prestamista elige su capacidad: con el 15 % de las cuotas llega al 60 % de los atrasos; con el 30 %, al 77 %."),
  N("**Cuándo fijar la fecha de pago.** H2 muestra que una cuota que vence justo antes del día de cobro se atrasa más del doble que una que vence justo después (26.2 % contra 12.1 %). Al armar el plan, conviene alinear el vencimiento con el día en que el cliente cobra."),
  N("**Cuánto pesa la cuota.** El atraso crece con la carga de la cuota sobre el ingreso. Para un cliente que ya tiene préstamo, se puede ofrecer más plazo o pago quincenal en lugar de semanal. Es una decisión sobre el diseño del plan; **no** se usa para negar crédito."),
  N("**Qué datos empezar a guardar.** El ciclo y el día de cobro del cliente aportan información y CrediSmart no los guarda. Capturarlos en el registro del cliente mejora el modelo y la decisión de la fecha de pago."),
  N("**Cómo tratar los pagos con fecha imposible.** Ponerlos en cuarentena para corrección humana en lugar de rechazarlos: hoy explican casi todos los errores de etiqueta que quedan."),
  ...fig("tablero_agenda.png", "Agenda de cobranza priorizada en el tablero: puntaje de riesgo por cuota, nivel, nivel de la Guía actual, razones principales y acción recomendada."),
];

const s9 = [
  H1("9. Valor agregado demostrado", true),
  P("La pregunta es qué aporta el componente **respecto al CrediSmart original**. Hoy el sistema ofrece la Guía de riesgo por cliente y la lista de morosos, que llega cuando la cuota ya venció. Con la misma capacidad de contacto (30 % de las cuotas), cada mes:"),
  ...tabla("Atrasos que se anticipan por mes contactando al 30 % de las cuotas", ["Método", "Atrasos alcanzados al mes", "Lempiras en esas cuotas al mes", "Contactos para llegar al 60 % de los atrasos"], v.comparacion.map((c) =>
    [c.metodo, `${c.atrasos_capturados_mes.toFixed(0)} de ${v.atrasos_por_mes.toFixed(0)} (${c.porcentaje_capturado.toFixed(0)} %)`, L(c.lempiras_en_cuotas_atrasadas_capturadas_mes), pc(c.contactos_para_capturar_60, 0)]),
    [3000, 2120, 2120, 2120], { derecha: [1, 2, 3] }),
  ...fig("valor_capturas.png", "Atrasos anticipados por mes con la misma capacidad de contacto.", 5.5),
  P(`**Eficiencia.** Para llegar al 60 % de los atrasos, el modelo requiere contactar al 15 % de las cuotas, contra el 27 % con la Guía actual y el 58 % al azar. Con 6 minutos por contacto, eso son unas **${v.horas_ahorradas_mes_vs_azar_para_capturar_60} horas al mes** menos que contactar al azar y unas 4.9 horas menos que guiarse por la Guía actual, para el mismo resultado.`),
  P("**Dinero.** La efectividad del contacto preventivo (qué parte de los atrasos se evita al llamar antes) no está medida, así que se presenta en tres escenarios:"),
  ...tabla("Valor mensual según la efectividad supuesta del contacto preventivo", ["Efectividad supuesta", "Atrasos evitados al mes", "Lempiras que llegan a tiempo al mes", "Atraso de más de 7 días"], v.escenarios.map((s) =>
    [pc(s.efectividad_supuesta, 0), s.atrasos_evitados_mes.toFixed(1), L(s.lempiras_que_llegan_a_tiempo_mes), `${s.tasa_atraso_7d_antes} % → ${s.tasa_atraso_7d_despues} %`]),
    [2200, 2200, 2760, 2200], { derecha: [1, 2, 3] }),
  P("**Costo.** Corre en la infraestructura gratuita que CrediSmart ya usa (Python, PostgreSQL y la API existente); el cálculo de toda la cartera tarda segundos. No requiere personal nuevo: reordena el trabajo que el prestamista ya hace."),
  P("**Diferenciación.** Las aplicaciones de cobranza para prestamistas de la región (PrestaBIT, PrestamistApp, Mis Préstamos) llevan cartera y rutas, pero ninguna explica por qué una cuota está en riesgo antes de que venza. Un puntaje explicable, medido contra lo que el sistema ya hacía y con las razones en lenguaje del prestamista, es una ventaja concreta para la plataforma."),
  ...fig("tablero_kpis.png", "Indicadores principales del tablero."),
  ...fig("tablero_agenda_credismart.png", "Cartera de demostración de CrediSmart, en el formato de su API de solo lectura, calificada con el modelo (8 de diciembre de 2026)."),
];

const s10 = [
  H1("10. Limitaciones"),
  B("**Datos generados.** El modelo recupera relaciones que sembramos; sus métricas demuestran el método, no el comportamiento de clientes reales. Con datos reales el desempeño será, casi con seguridad, menor."),
  B("**Efectividad del contacto supuesta.** El valor en lempiras depende de cuánto atraso evita un contacto preventivo, que no está medido. Por eso se presenta en escenarios."),
  B("**Lo que la API de CrediSmart no expone.** Perfil laboral, ciclo de ingreso, zona y fiador no salen por la API (los tres primeros ni siquiera se guardan), así que la cartera real se califica con la variante de solo historial. Los pagos reales incluyen mora, que el reparto simplificado del adaptador no separa. El adaptador se probó con un archivo en el formato de la API; la conexión en vivo con el sistema publicado queda pendiente."),
  B("**Horizonte de la agenda.** El modelo se entrenó para predecir tres días antes; la agenda califica con lo que se sabe hoy las cuotas de los próximos siete días, así que para las más lejanas la información es algo menos fresca."),
  B("**Error residual de etiqueta (1.5 %).** Proviene casi todo de los pagos con fecha imposible, que la regla rechaza."),
  B("**Pocas observaciones por cliente y por zona.** Las cuotas de un mismo cliente no son independientes y una zona puede parecer riesgosa por unos pocos clientes (lo mostró H5). Los intervalos por bootstrap por cliente lo consideran; las pruebas clásicas no."),
  B("**Variables sustitutas.** El ciclo de ingreso se relaciona con la ocupación. Se conserva por su sentido operativo, pero debe vigilarse con datos reales."),
  B("**Marco legal.** Las tasas efectivas de los préstamos del ejemplo superarían el tope que se cita para prestamistas no bancarios en Honduras, cuya vigencia no está confirmada. El modelo no evalúa la legalidad de los préstamos; es una pregunta pendiente para un abogado."),
];

const s11 = [
  H1("11. Futuras mejoras"), (lista = 3, null),
  N("**Piloto con grupo de control (8 semanas).** Contactar según el modelo a la mitad de las cuotas de riesgo alto y no adelantar el contacto en la otra mitad, para medir la efectividad real del contacto preventivo y reemplazar el supuesto del valor."),
  N("**Aplicar el modelo dentro de CrediSmart.** Usar el JSON exportado (riesgo-cuota-v1-historial.json) en una función pura del dominio de TypeScript y mostrar el nivel y las razones en Cobranza y Mi ruta de hoy, con una prueba de paridad que compare los puntajes de Python y de TypeScript (documentado en un ADR)."),
  N("**Capturar el perfil del cliente en CrediSmart.** Agregar ciclo y día de cobro, ocupación y rango de ingreso (opcionales) al registro del cliente, para usar el modelo completo y apoyar la decisión de la fecha de pago."),
  N("**Monitoreo.** Comparar cada mes los puntajes guardados en risk_scores con lo que realmente pasó (calibración y AUC por mes) y reentrenar cuando el desempeño caiga o cuando haya suficientes datos reales."),
  N("**Cuarentena de pagos con fecha imposible**, en lugar de rechazo, para que una persona corrija la fecha."),
  N("**Ejecución programada** del proceso cada noche (por ejemplo, con GitHub Actions) y carga incremental cuando el volumen lo justifique."),
  N("**Modelado de efecto (uplift):** con datos del piloto, priorizar no a quien más riesgo tiene, sino a quien más cambia su comportamiento con el contacto."),
  N("**Otras técnicas** que quedaron fuera de alcance: segmentación de clientes, pronóstico del flujo de caja de la cartera y, si la plataforma crece a muchos prestamistas, procesamiento distribuido (Spark o Kafka) como ruta de escalamiento."),
];

const ref = (t) => new Paragraph({ children: runs(t), indent: { left: 720, hanging: 720 }, spacing: { after: 160, line: 320 }, alignment: AlignmentType.LEFT });
const s12 = [
  H1("12. Bibliografía", true),
  ref("Breiman, L. (2001). Random forests. *Machine Learning, 45*(1), 5–32. https://doi.org/10.1023/A:1010933404324".replace(/\*/g, "")),
  ref("Efron, B., y Tibshirani, R. J. (1993). An introduction to the bootstrap. Chapman & Hall/CRC."),
  ref("Hosmer, D. W., Lemeshow, S., y Sturdivant, R. X. (2013). Applied logistic regression (3.ª ed.). Wiley."),
  ref("Kimball, R., y Ross, M. (2013). The data warehouse toolkit: The definitive guide to dimensional modeling (3.ª ed.). Wiley."),
  ref("Niculescu-Mizil, A., y Caruana, R. (2005). Predicting good probabilities with supervised learning. En Proceedings of the 22nd International Conference on Machine Learning (pp. 625–632). ACM."),
  ref("Pedregosa, F., Varoquaux, G., Gramfort, A., Michel, V., Thirion, B., Grisel, O., … Duchesnay, É. (2011). Scikit-learn: Machine learning in Python. Journal of Machine Learning Research, 12, 2825–2830."),
  ref("Ríos, N. (2026). Presentaciones de las semanas 1 a 9 de Ciencia de Datos II [Material de clase]. CEUTEC."),
  ref("Saito, T., y Rehmsmeier, M. (2015). The precision-recall plot is more informative than the ROC plot when evaluating binary classifiers on imbalanced datasets. PLOS ONE, 10(3), e0118432."),
  ref("Seabold, S., y Perktold, J. (2010). Statsmodels: Econometric and statistical modeling with Python. En Proceedings of the 9th Python in Science Conference (pp. 92–96)."),
  H2("Anexo. Repositorio y reproducción"),
  P("El código, los datos generados, los cuadernos ejecutados, las salidas y el tablero están en el repositorio **credismart-datos** (https://github.com/davidjoelrivas/credismart-datos). Para reproducir todo:"),
  B("Crear un entorno con Python 3.12 e instalar requirements.txt."),
  B("Ejecutar python -m credismart_datos.pipeline (opcional: definir DATABASE_URL para cargar el modelo dimensional en PostgreSQL)."),
  B("Abrir notebooks/01_eda.ipynb y notebooks/02_modelo.ipynb, y tablero/index.html en un navegador."),
  B("Para la cartera real: crear una clave de solo lectura en CrediSmart y ejecutar python -m credismart_datos.credismart --url https://credismart-98y5.onrender.com."),
];

const doc = new Document({
  creator: "David Joel Rivas Ortega", title: "CrediSmart: alerta temprana de atraso", description: "Proyecto final de Ciencia de Datos II",
  styles: {
    default: { document: { run: { font: FONT, size: 24 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 28, bold: true }, paragraph: { spacing: { before: 360, after: 200 }, outlineLevel: 0, keepNext: true } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 24, bold: true }, paragraph: { spacing: { before: 240, after: 120 }, outlineLevel: 1, keepNext: true } },
    ],
  },
  numbering: { config: [
    { reference: "vinetas", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] },
    { reference: "numeros", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] },
  ] },
  sections: [
    { properties: { page: { size: { width: 12240, height: 15840 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 } } }, children: portada },
    { properties: { page: { size: { width: 12240, height: 15840 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 }, pageNumbers: { start: 1 } } },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 20 })] })] }) },
      children: [...resumen, ...s1, ...s2, ...s3, ...s4, ...s5, ...s6, ...s7, ...s8, ...s9, ...s10, ...s11, ...s12].filter(Boolean) },
  ],
});
Packer.toBuffer(doc).then((buf) => { fs.writeFileSync("/home/claude/documento/Proyecto_Final_CrediSmart_DavidRivas_62311022.docx", buf); console.log("docx listo"); });
