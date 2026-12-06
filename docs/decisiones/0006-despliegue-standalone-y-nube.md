# 0006 — Despliegue standalone en Windows, listo para Azure/AWS

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
v0.1 debe correr en una sola máquina Windows; clientes con Azure o AWS deben poder instalarlo allí.

## Decisión
Un solo proceso (`presente servir`) con portal y tareas. Configuración solo por variables de
entorno (12-factor). Sin SDKs de nube en el núcleo. En nube: contenedor + PostgreSQL
administrado, secretos del almacén del proveedor inyectados como variables.

## Consecuencias
Mientras el programador viva en el proceso web, se despliega una sola instancia.
