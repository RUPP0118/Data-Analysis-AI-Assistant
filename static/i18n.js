// Interface language (English / Spanish). Loaded before app.js.
//
// t("English text", {vars}) returns the text in the chosen language. The English
// text is the key, so anything missing from the Spanish table simply stays in
// English. The language also travels to the server with every request (the
// X-Language header) so Claude answers, reports and generated text match it.

const LANG = (() => {
  try { return localStorage.getItem("lang") === "es" ? "es" : "en"; } catch (_) { return "en"; }
})();
const LOCALE = LANG === "es" ? "es-ES" : "en-US";
document.documentElement.lang = LANG;

const ES = {
  // Top bar, sidebar, start page (static HTML)
  "AI Data Scientist": "Científico de Datos IA",
  "＋ New chat": "＋ Nuevo chat",
  "Hide saved chats": "Ocultar chats guardados",
  "Show saved chats": "Mostrar chats guardados",
  "Search chats…": "Buscar chats…",
  "Search saved chats": "Buscar chats guardados",
  "Saved chats": "Chats guardados",
  "Team chats": "Chats del equipo",
  "⚙ Team settings": "⚙ Configuración del equipo",
  "Select": "Seleccionar",
  "Done": "Listo",
  "Select several chats": "Seleccionar varios chats",
  "Select all": "Seleccionar todo",
  "Delete": "Eliminar",
  "Delete ({n})": "Eliminar ({n})",
  "Language": "Idioma",
  "🚀 Autopilot": "🚀 Piloto automático",
  "Autopilot": "Piloto automático",
  "Give a goal; the assistant plans and runs a full analysis": "Indica un objetivo; el asistente planifica y realiza un análisis completo",
  "🧹 Data check": "🧹 Revisar datos",
  "Check the data for blanks, wrong types, duplicates and more; nothing changes without your approval":
    "Revisa los datos en busca de vacíos, tipos incorrectos, duplicados y más; nada cambia sin tu aprobación",
  "📑 Report & slides": "📑 Informe y diapositivas",
  "Write a management report and slide deck from this chat's analyses":
    "Redacta un informe para la dirección y una presentación a partir de los análisis de este chat",
  "⬇ Chat PDF": "⬇ PDF del chat",
  "Download this chat as a PDF": "Descargar este chat en PDF",
  "Start over": "Empezar de nuevo",
  "Restore the original data and clear this chat": "Restaurar los datos originales y borrar este chat",
  "Wait for the current analysis to finish": "Espera a que termine el análisis en curso",
  "Toggle light/dark theme": "Cambiar tema claro/oscuro",
  "What would you like to know about your data?": "¿Qué te gustaría saber sobre tus datos?",
  "Drag & drop files here": "Arrastra y suelta archivos aquí",
  "or click to browse · data: .csv, .xlsx, .json, .xml (and .tsv, .txt, .xls, .jsonl) · reports to summarize: .pdf, .docx · several files at once is fine":
    "o haz clic para buscar · datos: .csv, .xlsx, .json, .xml (y .tsv, .txt, .xls, .jsonl) · informes para resumir: .pdf, .docx · puedes subir varios archivos a la vez",
  "🔒 Privacy mode": "🔒 Modo privado",
  "for the next chat: Claude sees only column names and summary statistics (no example values or sample rows) and is told to print only aggregates, never individual records.":
    "para el próximo chat: Claude solo ve los nombres de las columnas y estadísticas resumidas (sin valores de ejemplo ni filas de muestra) y se le indica que muestre solo agregados, nunca registros individuales.",
  "Upload data files": "Subir archivos de datos",
  "Add more files to this chat": "Añadir más archivos a este chat",
  "■ Stop": "■ Detener",
  "Stop the analysis": "Detener el análisis",
  "Send": "Enviar",
  "Stopping…": "Deteniendo…",
  "Drop files to start a new chat": "Suelta los archivos para empezar un chat nuevo",
  "Drop files to add them to this chat": "Suelta los archivos para añadirlos a este chat",
  "⬇ Download PNG": "⬇ Descargar PNG",
  "Cancel": "Cancelar",
  "OK": "Aceptar",

  // Composer / status
  "Read-only team chat: use \"Make my own copy\" to continue the analysis":
    "Chat del equipo de solo lectura: usa \"Hacer mi propia copia\" para continuar el análisis",
  "Still working on the previous request…": "Todavía trabajando en la solicitud anterior…",
  "Ask a question about your data…": "Haz una pregunta sobre tus datos…",
  "Upload a dataset to get started…": "Sube un conjunto de datos para empezar…",
  "Request failed ({status})": "La solicitud falló ({status})",
  "Download failed ({status})": "La descarga falló ({status})",
  "just now": "ahora mismo",
  "{n} min ago": "hace {n} min",
  "{n} h ago": "hace {n} h",
  "Heads up: no Anthropic API key is configured yet. Add it to the .env file and restart the server, or the assistant can't answer questions.":
    "Atención: todavía no hay una clave de API de Anthropic configurada. Añádela al archivo .env y reinicia el servidor; si no, el asistente no puede responder preguntas.",

  // Sidebar lists
  "No chats match your search.": "Ningún chat coincide con tu búsqueda.",
  "No saved chats yet.": "Todavía no hay chats guardados.",
  "Set up a shared team folder in ⚙ Team settings to share chats.":
    "Configura una carpeta compartida del equipo en ⚙ Configuración del equipo para compartir chats.",
  "No team chats match your search.": "Ningún chat del equipo coincide con tu búsqueda.",
  "Nothing shared yet.": "Todavía no se ha compartido nada.",
  "you": "tú",
  "view only": "solo lectura",
  "syncing…": "sincronizando…",
  "Shared by {who}": "Compartido por {who}",
  "Stop sharing this chat with the team": "Dejar de compartir este chat con el equipo",
  "Stop sharing {title}": "Dejar de compartir {title}",
  "Shared with the team: update or stop sharing": "Compartido con el equipo: actualizar o dejar de compartir",
  "Share this chat with the team": "Compartir este chat con el equipo",
  "Share chat {title}": "Compartir el chat {title}",
  "Rename this chat": "Cambiar el nombre de este chat",
  "Rename chat {title}": "Cambiar el nombre del chat {title}",
  "Delete this chat": "Eliminar este chat",
  "Delete chat {title}": "Eliminar el chat {title}",
  "Select chat {title}": "Seleccionar el chat {title}",
  "Wait for the current analysis to finish before deleting that chat.":
    "Espera a que termine el análisis en curso antes de eliminar ese chat.",
  "Wait for the current analysis to finish before deleting this chat.":
    "Espera a que termine el análisis en curso antes de eliminar este chat.",
  "…and {n} more": "…y {n} más",
  "Delete {chats}? This removes them with their uploaded data and charts, and can't be undone.":
    "¿Eliminar {chats}? Se eliminarán junto con sus datos subidos y gráficos, y no se puede deshacer.",
  "Delete \"{title}\"? This removes the chat, its uploaded data, and its charts.":
    "¿Eliminar \"{title}\"? Se eliminará el chat, sus datos subidos y sus gráficos.",

  // Dataset badge, team sharing
  " + {n} more": " + {n} más",
  "Privacy mode: Claude sees no example values or sample rows": "Modo privado: Claude no ve valores de ejemplo ni filas de muestra",
  "read-only": "solo lectura",
  "shared without data (view only)": "compartido sin datos (solo lectura)",
  "Make my own copy": "Hacer mi propia copia",
  "Copy this chat (with its data) into your saved chats so you can keep analyzing":
    "Copia este chat (con sus datos) a tus chats guardados para seguir analizando",
  "Copying…": "Copiando…",
  "Stop sharing \"{title}\"? It will disappear from your teammates' lists. Copies they already made are not affected.":
    "¿Dejar de compartir \"{title}\"? Desaparecerá de las listas de tus compañeros. Las copias que ya hicieron no se ven afectadas.",
  "Stop sharing": "Dejar de compartir",
  "Share \"{title}\" with your team": "Compartir \"{title}\" con tu equipo",
  "This chat is already shared. Sharing again replaces the team's copy with the current version.":
    "Este chat ya está compartido. Volver a compartirlo reemplaza la copia del equipo por la versión actual.",
  "Teammates will see it under \"Team chats\" once Google Drive has synced it (usually within a minute).":
    "Tus compañeros lo verán en \"Chats del equipo\" cuando Google Drive lo sincronice (normalmente en menos de un minuto).",
  "Update shared copy": "Actualizar la copia compartida",
  "Share": "Compartir",
  "Share with team": "Compartir con el equipo",
  "Include the data": "Incluir los datos",
  "so teammates can download tables and make their own copy to continue the analysis. Without it they see the conversation, charts and results, but not your data files.":
    "para que tus compañeros puedan descargar tablas y hacer su propia copia para continuar el análisis. Sin ellos ven la conversación, los gráficos y los resultados, pero no tus archivos de datos.",
  "Team settings": "Configuración del equipo",
  "Share chats through a folder your whole team syncs, e.g. a shared Google Drive. Install Google Drive for desktop, make sure the team folder shows up in File Explorer, then paste its path here. Each teammate does this once on their laptop.":
    "Comparte chats mediante una carpeta que todo el equipo sincroniza, p. ej. un Google Drive compartido. Instala Google Drive para escritorio, comprueba que la carpeta del equipo aparece en el Explorador de archivos y pega aquí su ruta. Cada compañero lo hace una vez en su portátil.",
  "Team folder": "Carpeta del equipo",
  "Your name (shown on chats you share)": "Tu nombre (se muestra en los chats que compartes)",
  "Save": "Guardar",

  // Uploads and tables
  "This is a teammate's read-only chat. Click \"＋ New chat\" to start your own with these files.":
    "Este es un chat de solo lectura de un compañero. Haz clic en \"＋ Nuevo chat\" para empezar el tuyo con estos archivos.",
  "Please wait for the current request to finish before uploading more files.":
    "Espera a que termine la solicitud en curso antes de subir más archivos.",
  "Unsupported file type: {files}. Data: .csv, .tsv, .txt, .xlsx, .xls, .json, .jsonl, .xml. Reports: .pdf, .docx.":
    "Tipo de archivo no compatible: {files}. Datos: .csv, .tsv, .txt, .xlsx, .xls, .json, .jsonl, .xml. Informes: .pdf, .docx.",
  "Privacy mode is on, but reading a report means sending its full contents ({files}) to Claude. Continue?":
    "El modo privado está activado, pero leer un informe implica enviar todo su contenido ({files}) a Claude. ¿Continuar?",
  "Send to Claude": "Enviar a Claude",
  "Reading": "Leyendo",
  "Adding": "Añadiendo",
  "Uploading and profiling": "Subiendo y analizando",
  "Column": "Columna",
  "Type": "Tipo",
  "Missing": "Vacíos",
  "Unique": "Únicos",
  "Range / examples": "Rango / ejemplos",
  "{min} – {max} (mean {mean})": "{min} – {max} (media {mean})",
  "sheet": "hoja",
  "{rows} rows × {cols} columns": "{rows} filas × {cols} columnas",
  "data not shared": "datos no compartidos",
  "Download the current version of {name} as CSV": "Descargar la versión actual de {name} en CSV",
  "Possible join keys": "Posibles claves de unión",
  "{left} ↔ {right} on \"{cols}\": {pct}% of {right} values found in {left}":
    "{left} ↔ {right} por \"{cols}\": el {pct}% de los valores de {right} están en {left}",
  "{tables} from {files}": "{tables} de {files}",
  "AI overview unavailable: {error}": "Resumen de IA no disponible: {error}",
  "Try asking": "Prueba a preguntar",
  "Added {files}": "Añadido: {files}",
  "Available to the assistant as: {names}. Ask a question that uses it, e.g. to combine with your other data.":
    "Disponible para el asistente como: {names}. Haz una pregunta que lo use, p. ej. para combinarlo con tus otros datos.",
  "Available to the assistant as: {names}. Ask a question that uses them, e.g. to combine with your other data.":
    "Disponibles para el asistente como: {names}. Haz una pregunta que los use, p. ej. para combinarlos con tus otros datos.",

  // Live progress and answers
  "Thinking…": "Pensando…",
  "Reviewing the results…": "Revisando los resultados…",
  "Running code…": "Ejecutando código…",
  "Writing the report & slides…": "Redactando el informe y las diapositivas…",
  "Run {n}: running…": "Ejecución {n}: en curso…",
  "Run {n}: {outcome}": "Ejecución {n}: {outcome}",
  "Run {n}": "Ejecución {n}",
  "✗ error (Claude will try to fix it)": "✗ error (Claude intentará corregirlo)",
  "✓ done": "✓ hecho",
  "✗ error": "✗ error",
  "✓ ok": "✓ correcto",
  "Code": "Código",
  "Output": "Salida",
  "Error": "Error",
  "≈ ${usd} so far": "≈ ${usd} hasta ahora",
  "Show analysis code ({runs})": "Mostrar el código del análisis ({runs})",
  "stopped": "detenido",
  "Model + predict.py + train_model.py + README. Run it on your own computer; see README.txt inside.":
    "Modelo + predict.py + train_model.py + README. Ejecútalo en tu propio ordenador; consulta el README.txt incluido.",
  "{task}, predicts {target}": "{task}, predice {target}",
  "classification": "clasificación",
  "regression": "regresión",
  "model": "modelo",
  "Data updated: ": "Datos actualizados: ",
  "{name} now {rows} rows × {cols} columns": "{name} ahora tiene {rows} filas × {cols} columnas",
  "download CSV": "descargar CSV",
  ". Use \"Start over\" to restore the original data.": ". Usa \"Empezar de nuevo\" para restaurar los datos originales.",

  // Charts
  "Generated chart": "Gráfico generado",
  "✎ Edit labels": "✎ Editar etiquetas",
  "Edit the chart's title and axis labels (or click the text on the chart)":
    "Edita el título y las etiquetas de los ejes (o haz clic en el texto del gráfico)",
  "Download a high-resolution PNG": "Descargar un PNG de alta resolución",
  "Click to edit: {label}": "Haz clic para editar: {label}",
  "(none)": "(ninguno)",
  "Save labels": "Guardar etiquetas",
  "Figure title": "Título de la figura",
  "title": "título",
  "x-axis label": "etiqueta del eje x",
  "y-axis label": "etiqueta del eje y",
  "Panel {n} {what}": "Panel {n}: {what}",

  // Uploaded reports
  "Uploaded report": "Informe subido",
  "Key figures": "Cifras clave",
  "Figure": "Cifra",
  "Value": "Valor",
  "Context": "Contexto",
  "Method: {m}": "Método: {m}",
  "Caveats": "Advertencias",
  "Tables extracted ({n}), now available for analysis": "Tablas extraídas ({n}), ya disponibles para el análisis",
  "Tables were read from the PDF by the AI; spot-check important numbers.":
    "La IA leyó las tablas del PDF; comprueba las cifras importantes.",
  "Ask questions about this report, or compare it with your data.": "Haz preguntas sobre este informe o compáralo con tus datos.",

  // Data quality
  "🧹 Data cleaning applied": "🧹 Limpieza de datos aplicada",
  "Checking data quality…": "Revisando la calidad de los datos…",
  "🧹 No data quality issues found.": "🧹 No se encontraron problemas de calidad en los datos.",
  "🧹 Data quality review": "🧹 Revisión de la calidad de los datos",
  "{issues} found. Choose what to do with each; nothing changes until you click Apply.":
    "{issues} encontrados. Elige qué hacer con cada uno; nada cambia hasta que hagas clic en Aplicar.",
  "e.g. ": "p. ej. ",
  "Fix for {title}": "Corrección para {title}",
  " (recommended)": " (recomendado)",
  "Value to fill in": "Valor para rellenar",
  "Close": "Cerrar",
  "Apply selected changes": "Aplicar los cambios seleccionados",
  "No changes selected: every issue is set to \"Leave as is\".":
    "No hay cambios seleccionados: todos los problemas están en \"Dejar como está\".",
  "Type a value to fill in for: {title}": "Escribe un valor para rellenar en: {title}",
  "Apply these {changes}? (\"Start over\" can restore the original data.)":
    "¿Aplicar estos {changes}? (\"Empezar de nuevo\" puede restaurar los datos originales.)",
  "Apply changes": "Aplicar cambios",
  "Applied. See the summary below.": "Aplicado. Consulta el resumen a continuación.",

  // Autopilot
  "Describe what you want to find out. The assistant drafts a step-by-step analysis plan; you can edit, reorder, remove or add steps before it runs. It then runs each step, wraps up with conclusions, and writes the report & slides. Data is never changed during autopilot.":
    "Describe lo que quieres averiguar. El asistente prepara un plan de análisis paso a paso; puedes editar, reordenar, eliminar o añadir pasos antes de ejecutarlo. Después ejecuta cada paso, cierra con conclusiones y redacta el informe y las diapositivas. Los datos nunca se modifican durante el piloto automático.",
  "Goal": "Objetivo",
  "e.g. Figure out why customers churn and what we should do about it":
    "p. ej. Averiguar por qué se dan de baja los clientes y qué deberíamos hacer",
  "＋ Add step": "＋ Añadir paso",
  "Draft plan": "Preparar plan",
  "Re-draft plan": "Volver a preparar el plan",
  "Drafting…": "Preparando…",
  "Run plan": "Ejecutar plan",
  "Step title": "Título del paso",
  "What to analyze and why": "Qué analizar y por qué",
  "Move up": "Subir",
  "Move down": "Bajar",
  "Remove step": "Eliminar paso",
  "Run plan ({steps} + wrap-up)": "Ejecutar plan ({steps} + cierre)",
  "Describe the goal first.": "Primero describe el objetivo.",
  "Planning cost ≈ ${usd}. A full run usually takes several minutes and roughly $0.50–$2; the cost so far is shown while it runs, and you can press Stop at any time.":
    "Coste de la planificación ≈ ${usd}. Una ejecución completa suele tardar varios minutos y costar entre $0,50 y $2; el coste acumulado se muestra mientras se ejecuta y puedes pulsar Detener en cualquier momento.",
  "Add at least one step.": "Añade al menos un paso.",
  "Wrap-up: conclusions and recommendations": "Cierre: conclusiones y recomendaciones",
  "🚀 Autopilot stopped": "🚀 Piloto automático detenido",
  "🚀 Autopilot finished": "🚀 Piloto automático terminado",
  "estimated cost ≈ ${usd}": "coste estimado ≈ ${usd}",

  // Reset, downloads, report
  "Restore the original data and clear this conversation?": "¿Restaurar los datos originales y borrar esta conversación?",
  "Preparing PDF…": "Preparando el PDF…",
  "Selecting the key analyses and writing the report & slides…":
    "Seleccionando los análisis clave y redactando el informe y las diapositivas…",
  "Management report & slides": "Informe para la dirección y diapositivas",
  "Executive summary": "Resumen ejecutivo",
  "Recommendation: ": "Recomendación: ",
  "Key findings ({n})": "Hallazgos clave ({n})",
  "⬇ Report (PDF)": "⬇ Informe (PDF)",
  "⬇ Report (Word)": "⬇ Informe (Word)",
  "⬇ Slides (PowerPoint)": "⬇ Diapositivas (PowerPoint)",
  "Building PDF…": "Generando el PDF…",
  "Building Word file…": "Generando el archivo Word…",
  "Building slides…": "Generando las diapositivas…",
  "Built only from analyses already in this chat. Word and PowerPoint files are editable; re-generate after more analysis to include it.":
    "Creado solo a partir de los análisis de este chat. Los archivos Word y PowerPoint se pueden editar; vuelve a generarlos tras más análisis para incluirlos.",

  // Folders
  "＋ Folder": "＋ Carpeta",
  "Create a folder to organize chats": "Crea una carpeta para organizar los chats",
  "Move to…": "Mover a…",
  "Move to": "Mover a",
  "Move to a folder": "Mover a una carpeta",
  "Move chat {title} to a folder": "Mover el chat {title} a una carpeta",
  "Unfiled": "Sin carpeta",
  "Chats not in a folder": "Chats que no están en ninguna carpeta",
  "Click to open or close · drop a chat here to file it": "Haz clic para abrir o cerrar · suelta un chat aquí para archivarlo",
  "Rename folder": "Cambiar el nombre de la carpeta",
  "Rename folder {name}": "Cambiar el nombre de la carpeta {name}",
  "Delete folder (its chats move to Unfiled)": "Eliminar la carpeta (sus chats pasan a Sin carpeta)",
  "Delete folder {name}": "Eliminar la carpeta {name}",
  "Delete folder": "Eliminar carpeta",
  "Empty: drag chats here or use 📁": "Vacía: arrastra chats aquí o usa 📁",
  "＋ New folder…": "＋ Nueva carpeta…",
  "Name of the new folder:": "Nombre de la nueva carpeta:",
  "New name for the folder:": "Nuevo nombre para la carpeta:",
  "Delete the folder \"{name}\"? Its {chats} will move to Unfiled; no chats are deleted.":
    "¿Eliminar la carpeta \"{name}\"? Sus {chats} pasarán a Sin carpeta; no se elimina ningún chat.",
  "Delete the empty folder \"{name}\"?": "¿Eliminar la carpeta vacía \"{name}\"?",
  "New chat will be saved in 📁 {name}": "El nuevo chat se guardará en 📁 {name}",
  "(save unfiled instead)": "(guardarlo sin carpeta)",

  // Plural nouns used with plural(n, word)
  "file": "archivo", "files": "archivos",
  "table": "tabla", "tables": "tablas",
  "row": "fila", "rows": "filas",
  "chart": "gráfico", "charts": "gráficos",
  "run": "ejecución", "runs": "ejecuciones",
  "page": "página", "pages": "páginas",
  "issue": "problema", "issues": "problemas",
  "change": "cambio", "changes": "cambios",
  "step": "paso", "steps": "pasos",
  "chat": "chat", "chats": "chats",
  "duplicate row": "fila duplicada", "duplicate rows": "filas duplicadas",
  "self-corrected error": "error autocorregido", "self-corrected errors": "errores autocorregidos",
};

function t(text, vars) {
  const template = LANG === "es" && Object.prototype.hasOwnProperty.call(ES, text) ? ES[text] : text;
  return vars ? template.replace(/\{(\w+)\}/g, (match, key) => (key in vars ? String(vars[key]) : match)) : template;
}

function num(n) {
  return Number(n).toLocaleString(LOCALE);
}

// "3 files" / "3 archivos": the singular and plural ("…s") forms are both table keys.
function plural(n, word) {
  return `${num(n)} ${t(n === 1 ? word : `${word}s`)}`;
}

// Chart text field names come from the server as e.g. "Panel 2 y-axis label".
function fieldLabel(label) {
  const match = /^Panel (\d+) (.+)$/.exec(label);
  return match ? t("Panel {n} {what}", { n: match[1], what: t(match[2]) }) : t(label);
}

// Translate the static page: elements marked data-i18n (text), data-i18n-title,
// data-i18n-placeholder and data-i18n-aria hold the English text as their key.
function applyStaticTranslations() {
  if (LANG === "en") return;
  const key = (text) => text.replace(/\s+/g, " ").trim(); // HTML line breaks don't count
  document.querySelectorAll("[data-i18n]").forEach((node) => { node.textContent = t(key(node.textContent)); });
  for (const [attr, target] of [["data-i18n-title", "title"], ["data-i18n-placeholder", "placeholder"],
                                ["data-i18n-aria", "aria-label"]]) {
    document.querySelectorAll(`[${attr}]`).forEach((node) => node.setAttribute(target, t(key(node.getAttribute(target)))));
  }
  document.title = t("AI Data Scientist");
}

// Tell the server the interface language on every request it handles.
(() => {
  const originalFetch = window.fetch.bind(window);
  window.fetch = (url, options = {}) => {
    const headers = new Headers(options.headers || {});
    headers.set("X-Language", LANG);
    return originalFetch(url, { ...options, headers });
  };
})();
