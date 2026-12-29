"""Server-side language support (English / Spanish).

The page sends its interface language in the X-Language header; a middleware
in main.py stores it in LANG for the duration of the request. tr() translates
text the server generates itself (data check, report and slide headings, the
chat PDF, upload notes); Claude is told to answer in the same language.
English text is the lookup key, so anything untranslated stays in English.
"""
import time
from contextvars import ContextVar

LANG: ContextVar[str] = ContextVar("lang", default="en")

MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
             "octubre", "noviembre", "diciembre"]


def set_language(value: str | None):
    LANG.set("es" if (value or "").lower().startswith("es") else "en")


def is_spanish() -> bool:
    return LANG.get() == "es"


def tr(_text: str, **values) -> str:
    # (Positional-only name so a {text} placeholder can never clash with it.)
    template = ES.get(_text, _text) if is_spanish() else _text
    return template.format(**values) if values else template


def today() -> str:
    if is_spanish():
        now = time.localtime()
        return f"{now.tm_mday} de {MONTHS_ES[now.tm_mon - 1]} de {now.tm_year}"
    return time.strftime("%B %d, %Y")


def claude_language_rule() -> str:
    """Appended to Claude's instructions (or the user's message) when the interface is in Spanish."""
    if not is_spanish():
        return ""
    return ("Write everything for the user in Spanish (Spain/Latin America neutral): answers, explanations, "
            "chart titles and axis labels, and all text values. Keep code, column names and JSON keys as they are.")


ES = {
    # Uploads
    "comma": "comas", "semicolon": "punto y coma", "tab": "tabuladores", "pipe": "barras verticales",
    "Detected: {sep}-separated": "Detectado: separado por {sep}",
    ", comma decimals in {n} column{s} ({cols})": ", decimales con coma en {n} columna{s} ({cols})",
    "Records from \"{path}\".": "Registros de \"{path}\".",
    "Nested \"{field}\" lists, linked to {base} by {link}.": "Listas anidadas \"{field}\", vinculadas a {base} por {link}.",
    "One JSON object, loaded as a single row.": "Un único objeto JSON, cargado como una sola fila.",
    "{n} <{tag}> records.": "{n} registros <{tag}>.",
    "Table from {file}: {title}": "Tabla de {file}: {title}",

    # Autopilot headings shown in the chat
    "Autopilot step {i} of {n}: {title}": "Paso {i} de {n} del piloto automático: {title}",
    "Wrap-up: conclusions and recommendations": "Cierre: conclusiones y recomendaciones",
    "Pull together the findings from all previous steps into clear conclusions for the goal, with the evidence for each, "
    "concrete recommendations, and the main caveats. Run code only if a key number needs confirming.":
        "Reúne los hallazgos de todos los pasos anteriores en conclusiones claras para el objetivo, con la evidencia de "
        "cada una, recomendaciones concretas y las principales advertencias. Ejecuta código solo si hay que confirmar "
        "una cifra clave.",
    "Thinking…": "Pensando…",

    # Data quality check
    "Leave as is": "Dejar como está",
    "No change.": "Sin cambios.",
    "{count} fully duplicated rows": "{count} filas completamente duplicadas",
    "Rows where every column is identical to an earlier row.": "Filas en las que todas las columnas son idénticas a una fila anterior.",
    "Remove duplicate rows (keep the first)": "Eliminar las filas duplicadas (conservar la primera)",
    "Removes {count} rows.": "Elimina {count} filas.",
    "{col}: same value in every row": "{col}: el mismo valor en todas las filas",
    " (all blank)": " (todo vacío)",
    "A column with a single value carries no information for analysis.":
        "Una columna con un único valor no aporta información al análisis.",
    "Remove the column": "Eliminar la columna",
    "Removes column {col}.": "Elimina la columna {col}.",
    "Removes column {col} ({pct} blank).": "Elimina la columna {col} ({pct} vacía).",
    "Remove rows with a blank here": "Eliminar las filas con un vacío aquí",
    "Fill with the median ({v})": "Rellenar con la mediana ({v})",
    "Fill with the average ({v})": "Rellenar con la media ({v})",
    "Fill with the most common value ({v})": "Rellenar con el valor más frecuente ({v})",
    "Fills {n} blanks with {v}.": "Rellena {n} vacíos con {v}.",
    "Fill with a value I type…": "Rellenar con un valor que escribo…",
    "Fills {n} blanks with your value.": "Rellena {n} vacíos con tu valor.",
    "Add a \"was missing\" indicator column (keep blanks)": "Añadir una columna indicadora \"faltaba\" (mantener los vacíos)",
    "Adds column {col}_was_missing (1 for the {n} blank rows). Useful for models.":
        "Añade la columna {col}_was_missing (1 en las {n} filas vacías). Útil para modelos.",
    "{col}: {count} blank values": "{col}: {count} valores vacíos",
    "Choose how to handle them. Leaving them is often fine: the analysis handles blanks case by case.":
        "Elige cómo tratarlos. Dejarlos suele estar bien: el análisis trata los vacíos caso por caso.",
    "{col}: numbers stored as text": "{col}: números guardados como texto",
    "Values like these can't be summed, averaged or modeled until converted":
        "Valores como estos no se pueden sumar, promediar ni modelar hasta convertirlos",
    " (percent signs are removed, so 35% becomes 35).": " (se quitan los signos de porcentaje: 35% pasa a ser 35).",
    "Convert to numbers": "Convertir a números",
    "Converts the column to numbers": "Convierte la columna a números",
    "; {n} values that can't be read become blank.": "; {n} valores ilegibles quedan vacíos.",
    "{col}: dates stored as text": "{col}: fechas guardadas como texto",
    "Converting enables time trends and date math. Range: {start} to {end}.":
        "Convertirlas permite ver tendencias y calcular con fechas. Rango: {start} a {end}.",
    "Convert to dates": "Convertir a fechas",
    "Converts the column to dates": "Convierte la columna a fechas",
    "{col}: {n} category has inconsistent spellings": "{col}: {n} categoría tiene grafías inconsistentes",
    "{col}: {n} categories have inconsistent spellings": "{col}: {n} categorías tienen grafías inconsistentes",
    "Variants that differ only in case, spaces or punctuation: {described}.":
        "Variantes que solo difieren en mayúsculas, espacios o puntuación: {described}.",
    "Merge each group into one spelling (as shown)": "Unificar cada grupo en una sola grafía (como se indica)",
    "Changes {n} values.": "Cambia {n} valores.",
    "{col}: {count} values with extra spaces": "{col}: {count} valores con espacios de más",
    "Leading or trailing spaces make identical values look different (e.g. in joins and groups).":
        "Los espacios al principio o al final hacen que valores idénticos parezcan distintos (p. ej. en uniones y agrupaciones).",
    "Trim the spaces": "Quitar los espacios",
    "Trims {n} values.": "Recorta {n} valores.",
    "These values can't be right for this kind of column (data-entry errors or placeholders like -1).":
        "Estos valores no pueden ser correctos para este tipo de columna (errores de introducción o marcadores como -1).",
    "Make them blank": "Dejarlos vacíos",
    "Blanks {n} values.": "Vacía {n} valores.",
    "Remove those rows": "Eliminar esas filas",
    "{col}: {count} negative values": "{col}: {count} valores negativos",
    "{col}: {count} dates in the future": "{col}: {count} fechas en el futuro",
    "{col}: {count} extreme values": "{col}: {count} valores extremos",
    "Far outside the typical range ({q1} to {q3} for the middle half). Extreme values are often real "
    "(e.g. a very large customer), so check before changing them.":
        "Muy fuera del rango habitual ({q1} a {q3} para la mitad central). Los valores extremos suelen ser reales "
        "(p. ej. un cliente muy grande), así que revísalos antes de cambiarlos.",
    "Cap at the 1st/99th percentiles ({p1} to {p99})": "Limitar a los percentiles 1 y 99 ({p1} a {p99})",
    "Limits values to {p1}–{p99}.": "Limita los valores a {p1}–{p99}.",
    "{col}: {count} placeholder values meaning \"no value\"": "{col}: {count} valores de relleno que significan \"sin valor\"",
    "Values like {found} are used instead of leaving a cell empty. Treating them as blank keeps them out of averages, "
    "counts and categories. Run the check again afterwards to choose how to fill the blanks.":
        "Se usan valores como {found} en lugar de dejar la celda vacía. Tratarlos como vacíos evita que cuenten en "
        "medias, recuentos y categorías. Después, vuelve a ejecutar la revisión para elegir cómo rellenar los vacíos.",
    "Treat them as blank": "Tratarlos como vacíos",
    "{where}: treated {n} placeholder values (like \"?\") as blank.":
        "{where}: se trataron {n} valores de relleno (como \"?\") como vacíos.",
    # Cleaning log
    "{table}: removed {n} duplicate rows.": "{table}: se eliminaron {n} filas duplicadas.",
    "{table}: removed column {col}.": "{table}: se eliminó la columna {col}.",
    "{where}: removed {n} rows with a blank value.": "{where}: se eliminaron {n} filas con un valor vacío.",
    "the median": "la mediana", "the average": "la media", "the most common value": "el valor más frecuente",
    "a chosen value": "un valor elegido",
    "{where}: \"{fill}\" isn't a number, but this column is numeric.":
        "{where}: \"{fill}\" no es un número, pero esta columna es numérica.",
    "{where}: filled {n} blank values with {how} ({v}).": "{where}: se rellenaron {n} valores vacíos con {how} ({v}).",
    "{where}: added indicator column {col}_was_missing.": "{where}: se añadió la columna indicadora {col}_was_missing.",
    "{where}: converted text to numbers": "{where}: texto convertido a números",
    "{where}: converted text to dates": "{where}: texto convertido a fechas",
    " ({n} unreadable values became blank).": " ({n} valores ilegibles quedaron vacíos).",
    "{where}: merged inconsistent spellings ({n} values changed).": "{where}: se unificaron grafías inconsistentes ({n} valores cambiados).",
    "{where}: trimmed extra spaces.": "{where}: se recortaron los espacios de más.",
    "{where}: blanked {n} impossible values.": "{where}: se vaciaron {n} valores imposibles.",
    "{where}: removed {n} rows with impossible values.": "{where}: se eliminaron {n} filas con valores imposibles.",
    "{where}: removed {n} rows with extreme values.": "{where}: se eliminaron {n} filas con valores extremos.",
    "{where}: capped values to the 1st–99th percentile range ({p1}–{p99}).":
        "{where}: valores limitados al rango de los percentiles 1–99 ({p1}–{p99}).",

    # Reports, slides and the chat PDF
    "Executive summary": "Resumen ejecutivo",
    "Business question": "Pregunta de negocio",
    "Data": "Datos",
    "Approach": "Enfoque",
    "Key findings": "Hallazgos clave",
    "Predictive model": "Modelo predictivo",
    "Recommendations": "Recomendaciones",
    "Limitations and risks": "Limitaciones y riesgos",
    "Next steps": "Próximos pasos",
    "Appendix": "Anexo",
    "Technical notes": "Notas técnicas",
    "Data dictionary": "Diccionario de datos",
    "Recommendation": "Recomendación",
    "Recommendation:": "Recomendación:",
    "Column": "Columna", "Type": "Tipo", "Missing": "Vacíos", "Unique": "Únicos", "Range / examples": "Rango / ejemplos",
    "Table": "Tabla", "Source": "Origen", "Rows × columns": "Filas × columnas", "Notes": "Notas",
    "{min} – {max} (mean {mean})": "{min} – {max} (media {mean})",
    "{date} · Data: {files}": "{date} · Datos: {files}",
    "Prepared with the AI Data Scientist; all figures come from analyses run on the data.":
        "Preparado con el Científico de Datos IA; todas las cifras proceden de análisis realizados sobre los datos.",
    "page": "página", "of": "de",
    "What we set out to answer": "Qué queríamos responder",
    "How we approached it": "Cómo lo abordamos",
    "Limitations and next steps": "Limitaciones y próximos pasos",
    "Limitations": "Limitaciones",
    "Appendix: technical notes": "Anexo: notas técnicas",
    "Appendix: data dictionary - {table}": "Anexo: diccionario de datos - {table}",
    "Possible join keys": "Posibles claves de unión",
    "Conversation": "Conversación",
    "No questions have been asked in this chat yet.": "Todavía no se han hecho preguntas en este chat.",
    "AI Data Scientist report · exported {date} · data: {files}": "Informe del Científico de Datos IA · exportado el {date} · datos: {files}",
    "Answers were produced by an AI that ran Python on the data; the analysis code is available in the app.":
        "Las respuestas las generó una IA que ejecutó Python sobre los datos; el código del análisis está disponible en la aplicación.",
    "Q:": "P:",
    "Exported file: {name} ({rows} rows × {cols} columns)": "Archivo exportado: {name} ({rows} filas × {cols} columnas)",
    "Exported model: {name} ({task}{target})": "Modelo exportado: {name} ({task}{target})",
    ", predicts {target}": ", predice {target}",
    "Data updated: {name} now {rows} rows × {cols} columns.": "Datos actualizados: {name} ahora tiene {rows} filas × {cols} columnas.",
    "Files added to the chat: {names}": "Archivos añadidos al chat: {names}",
    "Error: {message}": "Error: {message}",
    "Management report and slides generated: \"{title}\"": "Informe para la dirección y diapositivas generados: \"{title}\"",
    "Autopilot: {goal}": "Piloto automático: {goal}",
    "Data cleaning applied:": "Limpieza de datos aplicada:",
    "Uploaded report: {title}": "Informe subido: {title}",
    "Figure": "Cifra", "Value": "Valor", "Context": "Contexto",
    "[chart no longer available]": "[gráfico ya no disponible]",
    "as": "como",
}
