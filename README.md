# NBA Props Lab

App **local** (corre en tu computadora) que analiza todos los días las apuestas de jugadores de la NBA: puntos, rebotes, asistencias, triples y sus combinaciones, tanto “Más de” como “Menos de”. Ordena los picks de mayor a menor probabilidad de cobrar, guarda los recomendados antes de cada partido y los califica solos.

> Es una herramienta de análisis: ninguna apuesta es segura. Apuesta solo lo que estés dispuesto a perder.

---

## 1. Instalación y arranque

Solo necesitas **Python 3.10 o superior**. No hace falta Node, Docker ni nada más.

- **Windows:** descarga Python de python.org y, en la primera pantalla del instalador, marca **“Add python.exe to PATH”**.
- **Mac:** descarga Python de python.org (o usa el que trae el sistema si es 3.10+).

| Sistema | Cómo abrir la app |
|---|---|
| Windows | Doble clic en `iniciar.bat` |
| Mac | Doble clic en `iniciar.command` (si macOS lo bloquea: clic derecho → Abrir). También: `python3 start.py` en la Terminal |
| Linux | `./iniciar.sh` |

La primera vez tarda 1-2 minutos: crea un entorno aislado (`.venv`), instala lo necesario y abre `http://127.0.0.1:8765` en tu navegador. Luego descarga el historial de la temporada (varios minutos la primera vez; después solo lo nuevo).

**Deja abierta la ventana negra** (la consola): es el “motor” de la app. Puedes cerrar el navegador; la app sigue trabajando mientras esa ventana esté abierta. Si das doble clic otra vez a `iniciar.bat`, no se abre una segunda copia: solo se abre el navegador.

Otros modos:

```
python start.py demo     # datos de demostración, sin internet (no descarga nada)
python start.py verify   # revisa que cada fuente de datos responda
python start.py test     # pruebas automáticas
```

### Actualizar a una versión nueva

1. Cierra la ventana negra.
2. Copia tu archivo `.env` (tus llaves) y la carpeta `data/` (tu historial y resultados) a un lugar seguro.
3. Borra la carpeta vieja y extrae el zip nuevo.
4. Pega de vuelta `.env` y `data/`.
5. Abre `iniciar.bat`. La página nueva aparece sola (no hace falta Ctrl+F5).

---

## 2. Cómo se usa

La app tiene dos pestañas.

### Picks

- **Hoy / Ayer:** marcador de los picks recomendados (ganados, perdidos, en juego, por jugarse).
- **🎯 Combinada del día:** los 3 mejores picks de partidos distintos (sin jugadores irregulares) y la probabilidad real de que salgan todos.
- **Filtros mínimos:** buscador, estadística (Todas, Puntos, Rebotes, Asistencias, Triples, Combinadas) y partido.
- **Picks recomendados:** numerados del 1 en adelante, de mayor a menor probabilidad de cobrar. Con “Todas” verás un pick por jugador (su mejor opción); al elegir una estadística verás el mejor lado de cada jugador en esa estadística.
- **Otras opciones:** picks de menor seguridad o de jugadores irregulares (cerrado por defecto).

Cada tarjeta muestra la abreviatura de los equipos con sus colores, la hora, el jugador, la apuesta (▲ verde = “Más de”, ▼ morado = “Menos de”), la probabilidad, el nivel y el momio. Cuando el partido empieza, la tarjeta muestra el estado en vivo. El **rojo solo significa “perdido”**.

**Clic en una tarjeta** abre el panel del jugador:

- **Recomendación:** apuesta, probabilidad, nivel, riesgo, momio y casa.
- **Gráfica:** sus últimos 5 partidos, con botones para ver los últimos 10 o los partidos contra ese rival (temporada actual y anterior). Las barras de color cumplieron la línea; las grises no. La línea punteada es la línea actual.
- **Aciertos:** cuántas veces cumplió en los últimos 5, últimos 10 y contra ese rival.
- **Mueve la línea:** solo en “Más de” de puntos (de 2 en 2, ±10), rebotes, asistencias y triples (de 1 en 1, ±4). Siempre en .5. Al mover la barra se recalculan al instante la probabilidad y los aciertos, y se sugiere la línea más alta con 70% o más. En los “Menos de” y en las combinadas no hay barra, porque la casa no permite modificarlos.
- **Por qué / Qué puede salir mal / Contexto:** razones, riesgos, forma de ambos equipos, cómo le va de local o visitante, bajas de los dos equipos y la proyección del modelo. “Ver todos los datos” muestra el detalle técnico.

### Resultados

- Resumen de los últimos 7 a 120 días: ganados-perdidos, % de acierto (contra el esperado) y unidades ganadas apostando 1 por pick.
- Lista de días a la izquierda; al elegir uno ves cada pick con su resultado.
- Desglose por nivel, estadística, tipo (“Más de”/“Menos de”), posición en la lista y picks de piso: sirve para ver qué está funcionando.

### Menú ⚙

- **Líneas de las casas:** pegar llaves, descargar manualmente (con costo estimado antes) y capturar las líneas de tu casa.
- **Buscar líneas ahora**, **Actualizar lesionados y Vegas**, **Actualizar historial y resultados:** normalmente no hace falta; la app lo hace sola.
- **Momios:** americanos (-110) o decimales (1.91).

---

## 3. Piloto automático (no tienes que descargar nada a mano)

Mientras la ventana negra esté abierta, cada **10 minutos** la app revisa qué toca y lo hace, aunque no tengas la página abierta:

| Qué | Cuándo |
|---|---|
| Historial (box scores de ayer) | Una vez al día después de las 5 a. m., o si tiene más de 12 h |
| Calificar resultados | Cada 10 min: días anteriores pendientes y picks en vivo de hoy |
| Lesionados (PDF oficial NBA + ESPN) y spread/total | Cada 30 min mientras queden partidos por empezar |
| Líneas reales de ESPN/DraftKings (sin llave) | Cada hora |
| Líneas reales de SportsGameOdds (llave gratis) | Cada 2 h desde las 8 a. m.; si aún no había props publicadas, reintenta a los 45 min (máx. 4 reintentos al día) |
| Calcular picks y guardar la “foto” del día | Cada 10 min mientras queden partidos por empezar |

Consumo de SportsGameOdds: ≈1 objeto por partido por consulta, unos 1,200 a 1,800 de los 2,500 gratis al mes. **The Odds API (de créditos) nunca se llama sola**: solo desde ⚙ → Líneas de las casas, con el costo a la vista.

La píldora junto a la fecha muestra “Automático · revisado hh:mm · N líneas hoy”.

### Regla de oro: líneas de antes del partido

- Las líneas, lesionados y Vegas de un partido **se congelan al empezar**. Nunca se guardan líneas en vivo (eso generaba “valores” falsos como un +400 a medio partido).
- Los picks recomendados se guardan antes de cada partido. Aunque abras la app después de que se jugaron, verás los mismos picks con las líneas que tenían, calificados.
- Si la app no estuvo abierta antes de un partido, ese partido no queda registrado (no se inventan picks después).

---

## 4. Fuentes de datos

| Dato | Fuente | Costo |
|---|---|---|
| Historial de partidos | stats.nba.com; si falla, ESPN (marcadores y box scores día por día) | Gratis |
| Lesionados | PDF oficial de la NBA (se publica cada 15 min) + ESPN de respaldo | Gratis |
| Spread y total | ESPN (DraftKings) | Gratis |
| Props (líneas de jugadores) | ESPN/DraftKings (sin llave), SportsGameOdds (llave gratis), captura manual | Gratis |
| Props bajo demanda | The Odds API | Créditos, solo si tú lo confirmas |
| Resultados en vivo | Marcador y box score de ESPN | Gratis |

Llaves en `.env` (o desde ⚙ → Líneas de las casas → Llaves):

```
SGO_API_KEY=        # https://sportsgameodds.com (plan gratis)
ODDS_API_KEY=       # https://the-odds-api.com (opcional)
ESPN_PROPS_ENABLED=1
```

Si no hay ninguna línea real, el modelo puede **estimar** la línea como lo haría una casa (mezcla de L5, L10 y temporada, defensa, bajas y cansancio, redondeo a .5, momio con comisión aproximada). Las estimadas solo se muestran si lo pides, y nunca entran a los resultados.

---

## 5. El modelo

Todos los parámetros están en `backend/config.py` (`ModelParams`).

### 5.1 Quién entra

- Jugadores activos en los últimos 14 días, con al menos 3 partidos y 14+ minutos.
- Triples: solo si intenta 2.5+ triples por partido.
- Solo partidos anteriores a la fecha analizada (**nunca** usa datos del mismo día: anti-fuga).

### 5.2 Proyección

1. **Base:** 50% temporada + 30% últimos 10 + 20% últimos 5 (con pocos partidos se completa con la temporada anterior).
2. **Ajustes de contexto** (con tope total de −10% a +12%):
   - Local o visitante: su propio historial; si tiene menos de 5 partidos en esa condición, efecto promedio (local +1%, visita −1.5%).
   - Historial contra el rival.
   - Ritmo de ambos equipos y total/spread de Vegas.
   - Defensa del rival en esa estadística exacta (por cada 100 posesiones; rebotes separados en ofensivos y defensivos). Los rankings van del 1 al 30, donde el 1 es el más rápido o el que más permite.
   - Cansancio: dos partidos seguidos o 3 en 4 noches (propio y del rival).
3. **Bajas con datos reales:** si falta un compañero, busca partidos en que el jugador ya jugó sin él (mismo equipo, temporada actual y anterior, los recientes pesan más). Con evidencia puede subir hasta +20%.

### 5.3 Probabilidad

- Distribución normal (puntos y combinadas grandes) o binomial negativa (rebotes, asistencias, triples) con empates.
- Se mezcla con la tasa real de aciertos (últimos 10 pesan más).
- **Mercado como ancla:** sin comisión, con la mediana de las casas. Mezcla 70% modelo / 30% mercado con 3+ casas; 80/20 con menos.
- **Autocalibración:** con 2,000+ picks calificados ajusta las probabilidades a lo que realmente pasó (peso n/(n+3000)).

### 5.4 Reglas y riesgos

- **Consistencia (0-100):** % de aciertos en la temporada y en los últimos 10, margen, variación, minutos estables y “mal día” que aun así cumple.
- **Jugador irregular:** números muy variables (más de 1.15× lo aceptado para esa estadística), muchos partidos muy lejos de la línea (más de 20%) o minutos inestables. No se recomienda y baja en la lista (salvo que sea pick de piso).
- **🛡 Pick de piso:** aun su 20% de peores partidos cumple la línea (+7 al puntaje).
- **Combinadas (PRA, PR, PA, RA):** si un componente viene ≥25% por encima de su rol en los últimos 5 (p. ej. rebotes o asistencias de un anotador), se marca riesgo “regresa a su nivel” y baja el puntaje. Al revés para los “Menos de”.
- **Rol:** “Más de” asistencias solo para generadores (4.5+ por partido) y “Más de” triples solo para tiradores de volumen (5+ intentos).
- **Línea inflada:** la casa subió la línea 15%+ sobre su mediana tras un partidazo o una racha.
- Otros riesgos: duda médica, posible paliza, cansancio, el mercado no está de acuerdo, “Menos de” a titulares de mucho volumen, “Menos de” con compañeros fuera, línea sospechosa (valor > 25%: casi siempre es un error de línea).

### 5.5 Puntaje, niveles y orden

- **Puntaje de confianza (0-100)** = 35% modelo clásico (aciertos, margen y contexto) + 25% consistencia + 40% probabilidad − riesgos.
- **Muy recomendable:** puntaje ≥ 68, probabilidad ≥ 57%, riesgo bajo, consistencia ≥ 50, no irregular.
- **Recomendable:** puntaje ≥ 61 y probabilidad ≥ 54%.
- No se recomienda si la casa cobra de más (valor < −4% con momio real) o si el riesgo es alto.
- **Orden de la lista (probabilidad de cobrar):** 45% probabilidad + 30% puntaje + 15% consistencia + % de aciertos como local o visitante (en esa condición) + forma de los equipos (últimos 10 y diferencia de puntos) − castigo a irregulares y riesgos.

### 5.6 Seguimiento (Resultados)

- Se guardan los recomendados (Muy recomendable y Recomendable), uno por jugador, sin riesgo alto, con líneas reales.
- Cada partido se congela al empezar; se califican en vivo con ESPN (“Ya cumplió” en cuanto supera la línea, “Ya no se cumple” en un “Menos de” que ya se pasó) y quedan como Ganó, Perdió, Empate o Anulada (no jugó).

---

## 6. Estructura del proyecto

```
iniciar.bat / iniciar.command / iniciar.sh   arranque con doble clic
start.py         crea .venv, instala dependencias y arranca (Windows, Mac, Linux)
run.py           servidor local en 127.0.0.1:8765
requirements.txt dependencias de Python
.env             tus llaves (se crea solo a partir de .env.example)
data/            base SQLite (nba_props.sqlite), caché y calibraciones
backend/
  api.py         API (FastAPI) y piloto automático
  ingest.py      descargas: historial, lesionados, Vegas, líneas automáticas
  storage.py     base de datos y congelado de líneas al empezar el partido
  tracker.py     picks guardados, estado en vivo e historial de resultados
  journal.py     diario de todos los picks y autocalibración
  config.py      parámetros del modelo
  common.py      zona horaria (America/Mexico_City), equipos, HTTP con caché
  sources/       nba.py · espn.py · espn_history.py · injury_pdf.py · odds_providers.py
  model/         features.py · engine.py · dist.py · estimator.py
  static/        interfaz ya compilada (no necesitas Node)
frontend/        código de la interfaz: React + TypeScript + Tailwind + Recharts
scripts/         verify_sources.py · make_demo_data.py
tests/           pruebas automáticas
```

### Endpoints principales

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/status` | Estado: historial, llaves, piloto automático, líneas de hoy |
| GET | `/api/day?date=AAAA-MM-DD` | Picks, partidos, lesionados y datos de jugadores |
| GET | `/api/tracker?date=` | Picks guardados del día con su estado en vivo |
| GET | `/api/tracker/history?days=30` | Resumen de resultados |
| POST | `/api/lines/auto?date=` | Buscar líneas gratis ahora |
| POST | `/api/lines/manual` | Capturar líneas de tu casa |
| GET/POST | `/api/lines/plan`, `/api/lines/fetch` | Costo estimado y descarga manual |
| POST | `/api/history/update` | Actualizar historial |
| POST | `/api/day/refresh?date=` | Actualizar lesionados y Vegas |

### Modificar la interfaz

```
cd frontend
npm install
npm run dev      # http://localhost:5173 (usa la API del 8765)
npm run build    # escribe la versión compilada en backend/static
```

---

## 7. Problemas comunes

| Problema | Solución |
|---|---|
| “python no se reconoce” (Windows) | Reinstala Python marcando “Add python.exe to PATH”, o usa `py start.py`. |
| “permission denied” (Mac) | Usa `python3 start.py` en la Terminal, dentro de la carpeta. |
| La página dice “Failed to fetch” | La ventana negra está cerrada o se detuvo: vuelve a abrir `iniciar.bat`. |
| Sigue apareciendo la versión vieja | Revisa que extrajiste el zip nuevo en la carpeta correcta y cierra/abre la ventana negra. |
| “Todavía no hay líneas reales” | Es normal temprano: la app reintenta sola. Con la llave de SportsGameOdds hay más cobertura. |
| El historial tarda mucho la primera vez | Descarga la temporada actual y la anterior (varios minutos). Después solo baja lo nuevo. |
| “database is locked” o errores raros en OneDrive | OneDrive puede bloquear la base mientras sincroniza. Pausa la sincronización o mueve la carpeta fuera de OneDrive (por ejemplo `C:\NBA Props Lab`). |
| Un día no aparece en Resultados | La app no estaba abierta antes de esos partidos. |
| Quiero empezar de cero | Cierra la app y borra `data/nba_props.sqlite` (perderás historial y resultados). |
