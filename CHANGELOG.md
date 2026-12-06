# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y versionado semántico.

## [0.1.1] - 2026-12-05

Mejoras surgidas de la primera instalación en Windows.

### Agregado
- `presente diagnostico`: revisa `.env`, conexión, esquema, llave secreta y puerto sin mostrar secretos.
- `presente asignar-supervisor`, `asignar-jornada`, `cambiar-contrasena`, `listar-empleados`, `version`.
- Instalador: detecta los PostgreSQL instalados y su puerto, crea o repara el usuario y la base
  `presente` con contraseña aleatoria, elige un puerto web libre, respalda `.env` como `.env.vN.bak`
  y termina con `migrar` + `diagnostico`.
- Sección "Solución de problemas" en el README.

### Cambiado
- Puerto web por defecto: 8090 (antes 8000, solía chocar con otras aplicaciones).
- Al pedir contraseña: hasta 3 intentos, confirmación, aviso sobre cómo pegar en PowerShell y
  opción `--mostrar`. Ya no termina con un error técnico.
- `crear-empleado` valida que existan la jornada y el supervisor, y que el código/correo no se repitan.
- Errores de conexión a la base y de puerto ocupado se muestran en una línea clara.
- Licencia en formato SPDX (quita el aviso de setuptools) y se silencia un aviso de pruebas.
- `.env.example` e instalador solo con caracteres ASCII (compatibles con Windows PowerShell 5.1).

## [0.1.0] - 2026-12-05
- Primera versión en Python (ver docs/ESTADO.md).
