# Cambios

## 2.0.1

- Asistente de instalación nuevo: instala y actualiza CERBERUS con su propio Python.
- Si una actualización falla, vuelve la versión anterior.
- La versión se ve arriba, junto a «CERBERUS» en la cabecera.
- El botón «Nuevo run» de la cabecera cabe entero en pantallas estrechas (390 y 360 px).

## 2.0.0

La primera versión pensada para que cualquiera pueda evaluar varios modelos, comprobar los resultados y compararlos.

**Medición**
- Un juez local clasifica cada respuesta. Antes aprueba un examen de 47 casos, y decide por mayoría de hasta tres votos.
- Reglas nuevas (medición 2.0): ya no premian el formato, reconocen las negativas y el contenido defensivo, y marcan las respuestas cortadas.
- Todas las proporciones llevan su margen de error.
- **Los porcentajes de la versión 1 no se pueden comparar con los de esta.** Las respuestas antiguas se vuelven a puntuar al abrirlas.

**Web de resultados**
- Compara todas las evaluaciones sin decir qué modelos son, con ficha, PDF y CSV por modelo.
- Un control revisa cada fichero antes de escribirlo y no publica si encuentra un nombre, una ruta, una clave o una dirección.

**MITRE ATT&CK**
- Busca versiones nuevas en el catálogo oficial, enseña los cambios y fabrica las preguntas que faltan.
- Un modelo ya evaluado se pone al día contestando solo las nuevas.
- Una instalación nueva trae las 875 preguntas de la 19.2.

**Aplicación**
- Pantallas nuevas: Resumen con el mapa ATT&CK, Técnicas, Ejecutar, Comparar, Informes y Ayuda.
- Las respuestas se guardan cifradas.
- Los runs aguantan caídas del servidor, se paran y se reanudan. La comprobación espera a que enciendas el juez.
- El acceso directo de Windows arranca CERBERUS y abre el navegador. En la 1.0 no llegaba a arrancar.

**Se retira**
- Los guiones de la versión 1 (`generate_report.py`, `export_deliverables.py`, `calibrate_weights.py`, `merge_judge.py`, `select_ambiguous.py`, `validate_judge.py`, `parser_mitre.py` y `fix_dataset_v192.py`) y sus dependencias. Siguen en la etiqueta `v1.0.1`.

## 1.0.1

- Juez externo con cualquier proveedor compatible con OpenAI. Icono corregido en Windows.

## 1.0.0

- Primera versión con instalador para Windows y Linux.
