"""Carga datos de prueba (ficticios) en la base configurada en .env, para probar Presente.

Uso (en C:\\PRESENTE con el entorno activado):
    python scripts\\datos_prueba.py

- Antes saca un respaldo automático: para quitar los datos de prueba, restaura ese respaldo
  desde el portal de Sistemas (o con `presente restaurar`).
- No modifica ni borra datos existentes; se niega a correr si ya hay datos de prueba.
- Todas las cuentas de prueba usan la contraseña indicada al final.
- NO ejecutar en la base de producción.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from presente.config import get_settings
from presente.db import session_scope
from presente.demo_data import PASSWORD, DemoError, generate
from presente.maintenance import schema_status
from presente.services import backup


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-respaldo", action="store_true", help="No sacar respaldo previo")
    ap.add_argument("--si", action="store_true", help="No pedir confirmación")
    ap.add_argument("--hoy", default="", help="Fecha de referencia AAAA-MM-DD (por omisión, hoy)")
    args = ap.parse_args()
    settings = get_settings()
    today = date.fromisoformat(args.hoy) if args.hoy else date.today()

    current, head, has_tables = schema_status(settings.database_url)
    if not has_tables or current != head:
        print("La base no está al día. Ejecuta primero:  presente migrar")
        return 1
    print("Se cargarán datos de prueba FICTICIOS (12 personas, 2 meses de checadas) en:")
    print("  ", settings.database_url.split("@")[-1])
    print("NO lo hagas en la base de producción.")
    if not args.si and input("Escribe SI para continuar: ").strip().upper() != "SI":
        print("Cancelado.")
        return 1
    if not args.sin_respaldo:
        if not backup.is_supported(settings):
            print("La base no es PostgreSQL: respáldala tú y usa --sin-respaldo.")
            return 1
        b = backup.create_backup(settings, "antes_datos_prueba", "datos-prueba")
        print(f"Respaldo previo: {b.name}  (restáuralo para quitar los datos de prueba)")
    try:
        with session_scope() as s:
            r = generate(s, today=today, tz=settings.tz)
    except DemoError as exc:
        print(exc)
        return 1

    print(f"\nListo. Periodo: {r.start:%d/%m/%Y} al {r.end:%d/%m/%Y}")
    print(f"Personas: {r.people}  Checadas: {r.punches}  Resúmenes: {r.statements}")
    print(f"\nCuentas (contraseña de todas: {PASSWORD}):")
    for code, name, email, role in r.accounts:
        print(f"  {code}  {role:<10} {name:<18} {email}")
    print("\nPendientes para RECURSOS HUMANOS (supervisor de vacaciones o sin jefe):")
    for who, items in r.pending_hr.items():
        print(f"  {who}: {len(items)} pendiente(s)")
        for i in items:
            print(f"      - {i}")
    print("\nPendientes para la supervisora del equipo A:")
    for who, items in r.pending_sup.items():
        print(f"  {who}: " + "; ".join(items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
