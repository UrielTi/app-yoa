"""Pruebas del backend de Inventario.

Correr desde la carpeta del proyecto:
    .venv\\Scripts\\python -m unittest discover -s tests -v
(o con probar.bat). Cada prueba usa una base de datos nueva en una carpeta temporal,
así que nunca toca los datos reales.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
os.environ.setdefault("INVENTARIO_DATOS", tempfile.mkdtemp(prefix="inventario-pruebas-"))
import app  # noqa: E402
import corrector  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


class Base(unittest.TestCase):
    """Base de datos vacía y aislada para cada prueba."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="inventario-prueba-", ignore_cleanup_errors=True)
        d = Path(self._tmp.name)
        self._parches = [mock.patch.multiple(app, DATA_DIR=d, DB_PATH=d / "inventario.db",
                                             FOTOS_DIR=d / "fotos", CONFIG_PATH=d / "config.json",
                                             RAPIDO_PATH=d / "rapido.db")]
        for p in self._parches:
            p.start()
        self.api = app.Api()

    def tearDown(self):
        import servidor
        servidor.detener()
        for p in self._parches:
            p.stop()
        self._tmp.cleanup()

    # ayudas
    def producto(self, tipo="Vidrio antiespía", refs=("A12",), costo=3000, precio=15000, stock=10, **extra):
        r = self.api.guardar_producto({"tipo": tipo, "refs": list(refs), "costo": costo, "precio": precio,
                                       "stock": stock, "stock_min": 2, **extra})
        self.assertTrue(r["ok"], r)
        return r["id"]

    def prod(self, pid):
        return next(p for p in self.api._productos_con_refs(app.conectar(), "1=1") if p["id"] == pid)

    def en_fecha(self, iso):
        """Hace que todo lo registrado dentro del bloque quede con esa fecha y hora."""
        return mock.patch.object(app, "ahora", return_value=iso)


# ------------------------------------------------------------------ productos
class TestProductos(Base):
    def test_stock_inicial_es_obligatorio_en_la_pc(self):
        for stock in ("", "0", 0, "-2", "abc"):
            r = self.api.guardar_producto({"tipo": "Estuche", "refs": ["G22"], "precio": 1, "stock": stock})
            self.assertFalse(r["ok"], f"stock={stock!r} debería fallar")
        pid = self.producto(stock="4")
        self.assertEqual(self.prod(pid)["stock"], 4)

    def test_el_celular_puede_crear_sin_stock(self):
        r = self.api.guardar_producto({"nombre": "Cargador rápido"})  # así llega desde el celular
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.prod(r["id"])["stock"], 0)

    def test_codigo_automatico_y_unico(self):
        codigos = {self.prod(self.producto(refs=(f"A{i}",)))["codigo"] for i in range(30)}
        self.assertEqual(len(codigos), 30)
        self.assertTrue(all(c.startswith("VIDANT-") and c[-3:].isdigit() for c in codigos), codigos)

    def test_no_permite_duplicar_tipo_con_las_mismas_referencias(self):
        self.producto(refs=("A12", "A13"))
        r = self.api.guardar_producto({"tipo": "vidrio ANTIESPIA", "refs": ["a13", " a12 "], "precio": 1, "stock": 1})
        self.assertFalse(r["ok"])
        self.assertIn("Ya existe", r["error"])

    def test_ubicacion_mesa_y_vitrina(self):
        casos = {"b2": "B2", "#1-a1": "#1-A1", "1a1": "#1-A1", " # 2 - b3": "#2-B3"}
        pid = self.producto()
        for escrito, guardado in casos.items():
            p = {**self.prod(pid), "ubicacion": escrito}
            self.assertTrue(self.api.guardar_producto(p)["ok"], escrito)
            self.assertEqual(self.prod(pid)["ubicacion"], guardado)
        for malo in ("#0-A1", "#1-", "12", "A"):
            self.assertFalse(self.api.guardar_producto({**self.prod(pid), "ubicacion": malo})["ok"], malo)

    def test_busqueda_sin_tildes_ni_mayusculas(self):
        self.producto("Vidrio antiespía", ("A12",))
        self.producto("Estuche silicón", ("G22",), ubicacion="#3-B2")
        self.assertEqual(len(self.api.listar_productos("VIDRIO antiespia a12")), 1)
        self.assertEqual(len(self.api.listar_productos("silicon")), 1)
        self.assertEqual(len(self.api.listar_productos("#3")), 1)
        self.assertEqual(self.api.listar_productos("vidrio g22"), [])

    def test_qr_que_abre_directo_el_producto(self):
        pid = self.producto()
        self.assertFalse(self.api.info_movil(pid)["ok"], "sin servidor no hay QR")
        self.api.puerto = 8765
        general, del_producto = self.api.info_movil(), self.api.info_movil(pid)
        self.assertNotIn("#foto=", general["url"])
        self.assertTrue(del_producto["url"].endswith(f"/m#foto={pid}"), del_producto["url"])
        self.assertNotIn(self.api.token, del_producto["url"], "el QR ya no lleva la llave: el celular emparejado la tiene")
        self.assertIn("<svg", del_producto["qr"])
        self.assertNotEqual(general["qr"], del_producto["qr"])

    def test_icono_del_tipo(self):
        pid = self.producto("Audífonos inalámbricos", (), icono="auricular-inalambrico")
        self.assertEqual(self.prod(pid)["icono"], "auricular-inalambrico")
        tid = self.prod(pid)["tipo_id"]
        # editar el tipo sin mandar categoría conserva la que tenía
        with app.conectar() as con:
            con.execute("UPDATE tipos SET categoria='Audio' WHERE id=?", (tid,))
        self.api.guardar_tipo({"id": tid, "nombre": "Audífonos TWS", "icono": "diadema-inalambrica"})
        t = next(t for t in self.api.listar_tipos() if t["id"] == tid)
        self.assertEqual((t["nombre"], t["icono"], t["categoria"]), ("Audífonos TWS", "diadema-inalambrica", "Audio"))
        # un icono con caracteres raros se limpia
        self.api.guardar_tipo({"id": tid, "nombre": "Audífonos TWS", "icono": "<script>x"})
        self.assertEqual(next(t for t in self.api.listar_tipos() if t["id"] == tid)["icono"], "scriptx")


# ------------------------------------------------------------------ ventas
class TestBuscar(Base):
    def test_referencia_completa_y_variaciones(self):
        p17 = self.producto("Vidrio blindado", ["iPhone 17 Pro"])
        pmax = self.producto("Vidrio blindado", ["iPhone 17 Pro Max"])
        self.producto("Vidrio blindado", ["iPhone 11 Pro", "iPhone 17"])   # sirve para el 17, pero no para el 17 Pro
        self.producto("Vidrio blindado", ["iPhone 12 Pro"])
        self.producto("Vidrio blindado", ["iPhone 170"])
        ids = [p["id"] for p in self.api.listar_productos("vidrio iphone 17 pro")]
        self.assertEqual(ids, [p17, pmax])            # la exacta primero, luego la variación
        self.assertEqual(len(self.api.listar_productos("17")), 3)   # no encuentra «170»
        self.assertEqual(len(self.api.listar_productos("blind")), 5)

    def test_ventas_por_referencia(self):
        a = self.producto("Vidrio blindado", ["iPhone 11 Pro", "iPhone 17"])
        b = self.producto("Vidrio blindado", ["iPhone 17 Pro"])
        va = self.api.registrar_venta([{"id": a, "cantidad": 1}], "", "Efectivo")["id"]
        vb = self.api.registrar_venta([{"id": b, "cantidad": 1}], "", "Efectivo")["id"]
        self.assertEqual([v["id"] for v in self.api.listar_ventas("17 pro")], [vb])
        self.assertEqual({v["id"] for v in self.api.listar_ventas("iphone 17")}, {va, vb})
        self.assertEqual([v["id"] for v in self.api.listar_ventas(f"#{va}")], [va])


class TestNuevo(Base):
    def venta_rapida_vieja(self, pid, cant, fecha):
        """Como quedaban antes las ventas rápidas: sin descontar el stock del inventario."""
        with app.conectar() as con:   # el stock no cambia: la venta vieja no lo tocaba
            con.execute("UPDATE productos SET stock = stock + ? WHERE id=?", (cant, pid))
        with self.en_fecha(fecha):
            r = self.api.rapido_registrar_venta([{"origen": "principal", "id": pid, "precio": 15000, "cantidad": cant}], "Efectivo")
        with app.conectar_rapido() as rc:
            rc.execute("UPDATE venta_items SET descontado_id=NULL WHERE venta_id=?", (r["id"],))
        return r["id"]

    def test_descontar_ventas_rapidas_viejas_una_sola_vez(self):
        a = self.producto("Vidrio", ["A15"], stock=10)
        b = self.producto("Estuche", ["A15"], stock=1)
        self.venta_rapida_vieja(a, 2, "2026-12-22T10:00:00")
        self.venta_rapida_vieja(a, 1, "2026-12-23T10:00:00")
        self.venta_rapida_vieja(b, 3, "2026-12-23T11:00:00")      # se vendieron más de los que dice el stock
        rid = self.api.rapido_guardar_producto({"nombre": "popsocket", "precio": 10000})["id"]
        self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 10000}], "Efectivo")
        pend = self.api.rapido_por_descontar()
        self.assertEqual(pend["unidades"], 6)
        self.assertEqual(pend["solo_rapido"], 1, "lo solo de Rápido no tiene stock: no se toca")
        r = self.api.rapido_descontar_pendientes()
        self.assertEqual((r["unidades"], len(r["omitidos"])), (3, 1))
        self.assertEqual((self.prod(a)["stock"], self.prod(b)["stock"]), (7, 1), "si no alcanza, ese no se toca")
        again = self.api.rapido_descontar_pendientes()
        self.assertEqual(again["unidades"], 0, "dos clics no descuentan dos veces")
        self.assertEqual(self.prod(a)["stock"], 7)
        # al pasar esas ventas al inventario no vuelve a descontar
        self.api.extraer_ventas([1, 2])
        self.assertEqual(self.prod(a)["stock"], 7)

    def test_deshacer_el_descuento(self):
        a = self.producto("Vidrio", ["A15"], stock=10)
        self.venta_rapida_vieja(a, 2, "2026-12-22T10:00:00")
        self.api.rapido_descontar_pendientes()
        self.assertEqual(self.prod(a)["stock"], 8)
        self.assertTrue(self.api.deshacer_extraccion()["ok"])
        self.assertEqual(self.prod(a)["stock"], 10)
        self.assertEqual(self.api.rapido_por_descontar()["unidades"], 2)

    def test_ventas_juntas_y_tablero(self):
        a = self.producto("Vidrio", ["A15"], costo=3000, precio=15000, stock=10)
        self.api.registrar_venta([{"id": a, "cantidad": 1}], "", "Efectivo")
        self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Nequi")
        todas = self.api.ventas_todas("", 50)
        self.assertEqual(sorted(v["origen"] for v in todas), ["principal", "rapido"])
        t = self.api.tablero()
        self.assertEqual((t["dia"]["total"], t["rapido"]["total"], t["rapido"]["ganancia"]), (15000, 15000, 12000))

    def test_gastos_del_dia(self):
        self.assertIn("en qué", self.api.crear_gasto("", 5000)["error"])
        self.assertIn("mayor", self.api.crear_gasto("Almuerzo", -1)["error"])
        g = self.api.crear_gasto("Almuerzo", 12000, "Efectivo")
        self.api.crear_gasto("Bolsas", 3000, "Nequi")
        d = self.api.gastos_dia()
        self.assertEqual((d["total"], d["efectivo"]), (15000, 12000))
        self.api.borrar_gasto(g["id"])
        self.assertEqual(self.api.gastos_dia()["total"], 3000)
        dia = self.api.rapido_registro("dia")["dias"][0]
        self.assertEqual((dia["gastado"], dia["queda"]), (3000, -3000))

    def test_caja_y_sobrante_del_dia(self):
        hoy = app.dt.date.today().isoformat()
        rid = self.api.rapido_guardar_producto({"nombre": "Estuche prueba", "precio": 20000})["id"]
        for metodo in ("Efectivo", "Nequi"):
            self.assertTrue(self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "cantidad": 1, "precio": 20000}], metodo)["ok"])
        self.api.crear_gasto("Almuerzo", 5000)
        self.assertTrue(self.api.guardar_dia_caja(hoy, "caja", 130000)["ok"])
        self.assertTrue(self.api.guardar_dia_caja(hoy, "sobrante", "3.000")["ok"], "con punto de miles")
        d = self.api.rapido_registro("dia")["dias"][0]
        self.assertEqual((d["transferencias"], d["sobrante"], d["caja"]), (20000, 3000, 130000))
        self.assertEqual((d["total"], d["queda"]), (43000, 38000), "el sobrante suma al total vendido; la caja solo se anota")
        self.assertEqual(d["efectivo"], 23000, "el sobrante en efectivo va a Efectivo")
        self.assertTrue(self.api.guardar_dia_caja(hoy, "sobrante_cuenta", 10000)["ok"])
        d = self.api.rapido_registro("dia")["dias"][0]
        self.assertEqual((d["efectivo"], d["transferencias"], d["sobrante_efectivo"], d["sobrante_cuenta"], d["sobrante"], d["total"]),
                         (23000, 30000, 3000, 10000, 13000, 53000), "el de la cuenta va a Transferencias; los dos al total")
        self.assertTrue(self.api.guardar_dia_caja(hoy, "caja", 50000)["ok"])
        h = self.api.movil_hoy("vendedora")
        ef = next(m for m in h["por_metodo"] if m["metodo"] == "Efectivo")
        self.assertEqual((h["vendido"], h["queda"], h["efectivo_caja"], h["caja"], ef["total"], ef["sobrante"]),
                         (53000, 48000, 18000, 50000, 23000, 3000), "el celular ve lo mismo que Ventas por día")
        self.assertEqual((h["transferencias"], h["sobrante_cuenta"]), (30000, 10000), "el de la cuenta, debajo de Transferencias")
        self.assertTrue(self.api.guardar_dia_caja(hoy, "sobrante_cuenta", "")["ok"])
        self.assertTrue(self.api.guardar_dia_caja(hoy, "sobrante", "")["ok"])
        self.assertTrue(self.api.guardar_dia_caja(hoy, "caja", None)["ok"])
        d = self.api.rapido_registro("dia")["dias"][0]
        self.assertEqual((d["total"], d["caja"], d["sobrante"]), (40000, None, 0), "vacío = se borra")
        ayer = (app.dt.date.today() - app.dt.timedelta(days=1)).isoformat()
        self.assertTrue(self.api.guardar_dia_caja(ayer, "caja", 80000)["ok"])
        self.assertEqual(self.api.rapido_registro("dia", ayer)["dias"][0]["caja"], 80000, "un día sin ventas también aparece")
        manana = (app.dt.date.today() + app.dt.timedelta(days=1)).isoformat()
        self.assertFalse(self.api.guardar_dia_caja(manana, "caja", 1)["ok"])
        self.assertFalse(self.api.guardar_dia_caja(hoy, "caja", -5)["ok"])
        self.assertFalse(self.api.guardar_dia_caja(hoy, "caja", "abc")["ok"])
        self.assertFalse(self.api.guardar_dia_caja(hoy, "otra", 1)["ok"])

    def test_anotaciones(self):
        self.assertIn("producto", self.api.guardar_anotacion({"producto": "", "modelos": "A16"})["error"])
        self.api.guardar_anotacion({"producto": "Vidrio A15", "modelos": "A16, A17", "sirve": 1})
        self.api.guardar_anotacion({"producto": "Estuche A05", "modelos": "A05s", "sirve": 0, "nota": "la cámara no cuadra"})
        self.assertIn("ya está", self.api.guardar_anotacion({"producto": "vidrio a15", "modelos": "a16, a17", "sirve": 1})["error"])
        self.assertEqual([a["producto"] for a in self.api.listar_anotaciones("a17")], ["Vidrio A15"])
        self.assertEqual([a["producto"] for a in self.api.listar_anotaciones("a05s")], ["Estuche A05"])
        self.assertEqual(self.api.listar_anotaciones("a1"), [], "el número completo")

    def test_facturas_de_proveedores(self):
        self.assertIn("proveedor", self.api.guardar_factura({"descripcion": "x", "total": 1})["error"])
        with self.en_fecha("2026-12-05T10:00:00"):
            pass
        f1 = self.api.guardar_factura({"proveedor": "Accesorios Juan", "descripcion": "20 vidrios A15", "categoria": "Vidrios",
                                       "total": 60000, "modalidad": "credito", "fecha": "2026-12-05"})
        self.assertTrue(f1["ok"], f1)
        rep = self.api.guardar_factura({"proveedor": "accesorios juan", "descripcion": "otra", "total": 60000,
                                        "modalidad": "credito", "fecha": "2026-12-05"})
        self.assertTrue(rep.get("repetida"), "avisa si parece repetida")
        deuda = self.api.deuda_proveedor("ACCESORIOS JUAN")
        self.assertEqual((deuda["total"], deuda["fechas"][0]["fecha_pago"]), (60000, "2026-12-31"))
        f2 = self.api.guardar_factura({"proveedor": "Accesorios Juan", "descripcion": "10 estuches", "categoria": "Estuches",
                                       "total": 40000, "modalidad": "credito", "fecha": "2026-12-06", "fecha_pago": "2026-12-31"})
        self.api.guardar_factura({"proveedor": "Cargadores SAS", "descripcion": "5 cargadores", "total": 50000, "fecha": "2026-12-06"})
        self.assertEqual(len(self.api.lista_proveedores()["proveedores"]), 2, "el mismo proveedor aunque se escriba distinto")
        r = self.api.proveedores_resumen("mes", "2026-12-10")
        self.assertEqual((r["invertido"], r["debe_total"], len(r["deudas"])), (150000, 100000, 1), "las deudas del mismo día van juntas")
        self.assertIn("Solo se le deben", self.api.pagar_facturas([f1["id"]], 70000)["error"])
        self.api.pagar_facturas([f1["id"]], 20000)
        self.assertEqual(self.api.proveedores_resumen("mes", "2026-12-10")["debe_total"], 80000)
        self.assertEqual(self.api.pagar_facturas([f1["id"], f2["id"]])["pagado"], 80000, "pagué todo")
        self.assertEqual(self.api.proveedores_resumen("mes", "2026-12-10")["debe_total"], 0)
        self.assertIn("ya están pagadas", self.api.pagar_facturas([f1["id"]])["error"])


class TestPreferencias(Base):
    def test_el_tema_se_recuerda_al_reabrir_la_app(self):
        self.assertEqual(self.api.preferencias(), {})
        self.assertTrue(self.api.guardar_preferencia("tema", "dark")["ok"])
        self.assertTrue(self.api.guardar_preferencia("r-pend-oculto", 3)["ok"])
        token = self.api.token
        otra = app.Api()   # como cerrar y volver a abrir
        self.assertEqual(otra.preferencias(), {"tema": "dark", "r-pend-oculto": 3})
        self.assertEqual(otra.token, token, "guardar preferencias no cambia el enlace del celular")
        self.assertTrue(otra.guardar_preferencia("r-pend-oculto", None)["ok"])
        self.assertEqual(otra.preferencias(), {"tema": "dark"})

    def test_rechaza_valores_raros(self):
        self.assertFalse(self.api.guardar_preferencia("tema", "morado")["ok"])
        self.assertFalse(self.api.guardar_preferencia("otra-cosa", 1)["ok"])


class TestVentas(Base):
    def setUp(self):
        super().setUp()
        self.vidrio = self.producto("Vidrio", ("A12",), costo=3000, precio=15000, stock=10)
        self.estuche = self.producto("Estuche", ("A12",), costo=5000, precio=20000, stock=5)
        self.cargador = self.producto("Cargador", (), costo=10000, precio=25000, stock=2)

    def vender(self, items, metodo="Nequi", descuento=0):
        return self.api.registrar_venta([{"id": i, "cantidad": c} for i, c in items], "", metodo, descuento)

    def test_metodo_de_pago_obligatorio(self):
        r = self.vender([(self.vidrio, 1)], metodo="  ")
        self.assertFalse(r["ok"])
        self.assertEqual(self.prod(self.vidrio)["stock"], 10)

    def test_pack_descuenta_el_stock_de_cada_producto(self):
        r = self.vender([(self.vidrio, 1), (self.estuche, 1), (self.cargador, 1)], "Bancolombia")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["total"], 60000)
        self.assertEqual([self.prod(p)["stock"] for p in (self.vidrio, self.estuche, self.cargador)], [9, 4, 1])
        v = self.api.listar_ventas()[0]
        self.assertEqual((v["metodo_pago"], len(v["items"])), ("Bancolombia", 3))

    def test_no_vende_mas_de_lo_que_hay(self):
        r = self.vender([(self.vidrio, 1), (self.cargador, 3)])
        self.assertFalse(r["ok"])
        self.assertIn("Stock insuficiente", r["error"])
        self.assertEqual(self.prod(self.vidrio)["stock"], 10, "no debe vender a medias")

    def test_descuento_por_monto(self):
        r = self.vender([(self.vidrio, 1), (self.cargador, 1)], descuento=5000)  # 40.000 − 5.000
        self.assertEqual(r["total"], 35000)
        v = self.api.listar_ventas()[0]
        self.assertEqual((v["total"], v["descuento"]), (35000, 5000))
        t = self.api.resumen("dia")["totales"]
        self.assertEqual((t["total"], t["descuentos"], t["ganancia"]), (35000, 5000, 35000 - 13000))

    def test_descuento_invalido(self):
        for d in (40000, 50000, -1, "abc"):
            self.assertFalse(self.vender([(self.vidrio, 1), (self.cargador, 1)], descuento=d)["ok"], d)
        self.assertEqual(self.prod(self.vidrio)["stock"], 10)

    def test_anular_devuelve_el_stock_y_sale_del_reporte(self):
        vid = self.vender([(self.vidrio, 2)])["id"]
        self.assertTrue(self.api.anular_venta(vid)["ok"])
        self.assertEqual(self.prod(self.vidrio)["stock"], 10)
        self.assertEqual(self.api.resumen("dia")["totales"]["total"], 0)
        self.assertFalse(self.api.anular_venta(vid)["ok"], "no se anula dos veces")

    def test_reporte_por_metodo_de_pago(self):
        self.vender([(self.vidrio, 1)], "Nequi")
        self.vender([(self.vidrio, 2)], "Nequi")
        self.vender([(self.estuche, 1)], "Efectivo")
        self.vender([(self.estuche, 1)], "Daviplata")
        por = {m["metodo"]: (m["ventas"], m["total"]) for m in self.api.resumen("dia")["por_metodo"]}
        self.assertEqual(por, {"Nequi": (2, 45000), "Efectivo": (1, 20000), "Daviplata": (1, 20000)})
        self.assertIn("Daviplata", self.api.metodos_pago()["otros"])

    def test_comprobante_solo_jpeg_y_reemplaza_el_anterior(self):
        vid = self.vender([(self.vidrio, 1)])["id"]
        self.assertFalse(self.api.guardar_comprobante(vid, b"\x89PNG....")["ok"])
        uno = self.api.guardar_comprobante(vid, JPEG)["comprobante"]
        dos = self.api.guardar_comprobante(vid, JPEG)["comprobante"]
        self.assertFalse((app.FOTOS_DIR / uno).exists(), "la foto anterior se borra")
        self.assertTrue((app.FOTOS_DIR / dos).exists())
        self.assertFalse(self.api.guardar_comprobante(9999, JPEG)["ok"])


# ------------------------------------------------------------------ historial de registros
class TestRegistros(Base):
    def test_agrupa_por_dia_nuevos_y_reposiciones(self):
        with self.en_fecha("2026-12-01T09:15:00"):
            a = self.producto("Vidrio", ("A12",), costo=3000, precio=15000, stock=10)
            self.producto("Estuche", ("G22",), costo=5000, precio=20000, stock=4)
        with self.en_fecha("2026-12-03T16:40:00"):
            self.assertTrue(self.api.entrada_stock(a, 5, 4000, "Proveedor Juan")["ok"])
        r = self.api.historial_registros("mes", "2026-12-15")
        self.assertEqual([d["fecha"] for d in r["dias"]], ["2026-12-03", "2026-12-01"])  # más reciente primero
        d3, d1 = r["dias"]
        self.assertEqual((d1["nuevos"], d1["reposiciones"], d1["unidades"]), (2, 0, 14))
        self.assertEqual(d1["inversion"], 10 * 3000 + 4 * 5000)
        self.assertEqual((d3["nuevos"], d3["reposiciones"], d3["unidades"]), (0, 1, 5))
        repo = d3["registros"][0]
        self.assertEqual((repo["movimiento"], repo["costo_unit"], repo["nota"]), ("reposicion", 4000, "Proveedor Juan"))
        self.assertEqual(repo["ganancia_unit"], 11000)
        self.assertAlmostEqual(repo["margen_pct"], 73.3, places=1)
        t = r["totales"]
        self.assertEqual((t["nuevos"], t["reposiciones"], t["unidades"]), (2, 1, 19))
        self.assertEqual(t["inversion"], 50000 + 20000)
        self.assertEqual(t["valor_venta"], 15 * 15000 + 4 * 20000)
        self.assertEqual(t["ganancia_esperada"], t["valor_venta"] - t["inversion"])

    def test_el_periodo_filtra_por_fechas(self):
        with self.en_fecha("2026-11-30T10:00:00"):
            self.producto("Vidrio", ("A12",))
        with self.en_fecha("2026-12-01T10:00:00"):
            self.producto("Vidrio", ("A13",))
        self.assertEqual(self.api.historial_registros("mes", "2026-12-01")["totales"]["nuevos"], 1)
        self.assertEqual(self.api.historial_registros("dia", "2026-11-30")["totales"]["nuevos"], 1)
        self.assertEqual(self.api.historial_registros("anio", "2026-06-01")["totales"]["nuevos"], 2)
        self.assertEqual(self.api.historial_registros("dia", "2026-12-02")["dias"], [])

    def test_ajuste_no_cuenta_como_inversion(self):
        with self.en_fecha("2026-12-05T10:00:00"):
            pid = self.producto(costo=2000, precio=10000, stock=10)
            self.api.entrada_stock(pid, -3, None, "Se partieron")
        r = self.api.historial_registros("dia", "2026-12-05")
        movs = sorted(f["movimiento"] for f in r["dias"][0]["registros"])
        self.assertEqual(movs, ["ajuste", "nuevo"])
        self.assertEqual((r["totales"]["unidades"], r["totales"]["inversion"], r["totales"]["ajustes"]), (10, 20000, 1))

    def test_margen_historico_no_cambia_si_luego_sube_el_precio(self):
        with self.en_fecha("2026-12-05T10:00:00"):
            pid = self.producto(costo=5000, precio=10000, stock=2)
        self.api.guardar_producto({**self.prod(pid), "precio": 20000})
        f = self.api.historial_registros("dia", "2026-12-05")["dias"][0]["registros"][0]
        self.assertEqual((f["precio_unit"], f["margen_pct"]), (10000, 50.0))

    def test_producto_creado_sin_stock_y_producto_eliminado(self):
        with self.en_fecha("2026-12-07T08:00:00"):
            cel = self.api.guardar_producto({"nombre": "Cable tipo C"})["id"]  # desde el celular
            pid = self.producto()
        self.api.eliminar_producto(pid)
        regs = {f["producto_id"]: f for f in self.api.historial_registros("dia", "2026-12-07")["dias"][0]["registros"]}
        self.assertEqual((regs[cel]["movimiento"], regs[cel]["cantidad"]), ("nuevo", 0))
        self.assertFalse(regs[pid]["activo"], "lo eliminado se conserva en el historial")

    def test_busqueda_en_el_historial(self):
        with self.en_fecha("2026-12-08T08:00:00"):
            self.producto("Vidrio antiespía", ("A12",))
            self.producto("Estuche", ("G22",))
        r = self.api.historial_registros("dia", "2026-12-08", "antiespia a12")
        self.assertEqual([f["producto"] for d in r["dias"] for f in d["registros"]], ["Vidrio antiespía · A12"])
        self.assertEqual(r["totales"]["nuevos"], 1)

    def test_entradas_antiguas_sin_precio_guardado_usan_el_precio_actual(self):
        with self.en_fecha("2026-12-09T08:00:00"):
            pid = self.producto(costo=1000, precio=4000, stock=1)
        with app.conectar() as con:  # como quedaron las bases anteriores a esta versión
            con.execute("UPDATE entradas SET precio_unit=NULL")
        f = self.api.historial_registros("dia", "2026-12-09")["dias"][0]["registros"][0]
        self.assertEqual((f["producto_id"], f["precio_unit"], f["margen_pct"]), (pid, 4000, 75.0))


# ------------------------------------------------------------------ modo rápido
class TestRapido(Base):
    def rapido(self, nombre="Estuche iPhone 15", precio=45000):
        r = self.api.rapido_guardar_producto({"nombre": nombre, "precio": precio})
        self.assertTrue(r["ok"], r)
        return r["id"]

    def vender(self, *lineas, metodo="Nequi", descuento=0):
        r = self.api.rapido_registrar_venta([dict(zip(("origen", "id", "precio", "cantidad"), l)) for l in lineas],
                                            metodo, descuento)
        self.assertTrue(r["ok"], r)
        return r["id"]

    def principal(self):
        with app.conectar() as con:
            return {"ventas": con.execute("SELECT COUNT(*) FROM ventas").fetchone()[0],
                    "productos": con.execute("SELECT COUNT(*) FROM productos").fetchone()[0],
                    "entradas": con.execute("SELECT COUNT(*) FROM entradas").fetchone()[0]}

    def test_solo_nombre_y_precio_y_sin_repetidos(self):
        self.assertFalse(self.api.rapido_guardar_producto({"nombre": "  ", "precio": 1000})["ok"])
        self.assertIn("precio", self.api.rapido_guardar_producto({"nombre": "Cable", "precio": ""})["error"])
        self.rapido("Cable USB-C", 12000)
        self.assertIn("Ya está", self.api.rapido_guardar_producto({"nombre": "cable  usb-c", "precio": 9000})["error"])

    def test_vender_en_rapido_descuenta_el_stock_del_inventario(self):
        pid = self.producto(stock=5)
        antes = self.principal()
        rid = self.rapido()
        vid = self.vender(("rapido", rid, 40000, 1), ("principal", pid, 15000, 2))
        self.assertEqual(self.principal(), antes, "vender en Rápido no crea ventas ni entradas en el principal")
        self.assertEqual(self.prod(pid)["stock"], 3, "pero sí descuenta el stock del producto del inventario")
        r = self.api.rapido_registrar_venta([{"origen": "principal", "id": pid, "precio": 15000, "cantidad": 4}], "Efectivo")
        self.assertIn("Solo quedan 3", r["error"])
        self.assertTrue(self.api.rapido_anular_venta(vid)["ok"])
        self.assertEqual(self.prod(pid)["stock"], 5, "anular la venta rápida devuelve el stock")
        disp = self.api.rapido_productos("")
        self.assertEqual([r["id"] for r in disp["rapidos"]], [rid])
        self.assertIn(pid, [p["id"] for p in disp["principal"]], "pero sí puede vender lo del inventario principal")

    def test_venta_con_precio_cambiado_y_descuento(self):
        rid = self.rapido(precio=45000)
        self.assertIn("método", self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid}], "")["error"])
        self.assertFalse(self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid}], "Nequi", 45000)["ok"])
        vid = self.vender(("rapido", rid, 40000, 1), descuento=5000)
        v = self.api.rapido_ventas()[0]
        self.assertEqual((v["id"], v["subtotal"], v["descuento"], v["total"]), (vid, 40000, 5000, 35000))
        self.assertEqual((v["items"][0]["precio_lista"], v["items"][0]["precio_unit"]), (45000, 40000))

    def test_extraer_producto_trae_sus_ventas_y_cuadra_el_stock(self):
        with self.en_fecha("2026-12-01T10:00:00"):
            rid = self.rapido(precio=45000)
        with self.en_fecha("2026-12-02T15:30:00"):
            self.vender(("rapido", rid, 45000, 1), metodo="Efectivo")
        with self.en_fecha("2026-12-03T11:00:00"):
            self.vender(("rapido", rid, 42000, 1), descuento=2000)
        lista = self.api.extraccion_productos("2026-12-01", "2026-12-01")["productos"]
        self.assertEqual([(p["id"], p["pendientes"]) for p in lista], [(rid, 2)], "muestra lo ya vendido")
        self.assertEqual(self.api.extraccion_productos("2026-12-02", "2026-12-31")["productos"], [], "filtra por día de registro")

        self.assertIn("proveedor", self.api.extraer_productos([{"id": rid, "costo": "", "disponible": 3}])["error"])
        self.assertEqual(self.principal()["productos"], 0, "si falta el costo no se pasa nada")

        r = self.api.extraer_productos([{"id": rid, "tipo": "Estuche", "refs": ["iPhone 15"], "costo": 18000, "disponible": 3}])
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["creados"], r["ventas"]), (1, 2))
        pid = r["ids"][0]
        p = self.prod(pid)
        self.assertEqual((p["nombre_completo"], p["costo"], p["precio"], p["stock"]), ("Estuche · iPhone 15", 18000, 45000, 3))
        with app.conectar() as con:
            e = dict(con.execute("SELECT * FROM entradas WHERE producto_id=?", (pid,)).fetchone())
            ventas = [dict(v) for v in con.execute("SELECT fecha, total, costo, descuento, metodo_pago, rapido_id FROM ventas ORDER BY fecha")]
        self.assertEqual((e["cantidad"], e["fecha"]), (5, "2026-12-01T10:00:00"), "entra lo vendido + lo disponible, el día que se registró")
        self.assertEqual([(v["fecha"][:10], v["total"], v["costo"], v["metodo_pago"]) for v in ventas],
                         [("2026-12-02", 45000, 18000, "Efectivo"), ("2026-12-03", 40000, 18000, "Nequi")])
        mes = self.api.resumen("mes", "2026-12-10")["totales"]
        self.assertEqual((mes["ventas"], mes["total"], mes["ganancia"]), (2, 85000, 49000))
        self.assertEqual(self.api.historial_registros("dia", "2026-12-01")["totales"]["inversion"], 90000)

        # no se puede pasar dos veces, ni anular en Rápido lo que ya está en el principal
        self.assertIn("ya se extrajo", self.api.extraer_productos([{"id": rid, "costo": 1, "disponible": 1}])["error"])
        rv = self.api.rapido_ventas()[0]
        self.assertTrue(rv["extraida"])
        self.assertIn("principal", self.api.rapido_anular_venta(rv["id"])["error"])
        self.assertEqual(self.api.pendientes_rapido(), {"productos": 0, "ventas": 0})

    def test_sumar_a_un_producto_existente(self):
        pid = self.producto(stock=4)
        rid = self.rapido("Vidrio A12", 15000)
        self.vender(("rapido", rid, 15000, 1))
        sug = self.api.extraccion_productos()["productos"][0]
        r = self.api.extraer_productos([{"id": rid, "principal_id": pid, "costo": 3500, "disponible": 2}])
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["creados"], r["sumados"], r["ventas"]), (0, 1, 1))
        self.assertEqual((self.prod(pid)["stock"], self.prod(pid)["costo"]), (4 + 3 - 1, 3500))
        self.assertNotIn(pid, [p["id"] for p in self.api.rapido_productos()["principal"]], "ya no sale repetido para vender")
        self.assertIsNone(sug["sugerido"])

    def test_no_crea_un_producto_repetido(self):
        pid = self.producto(tipo="Cargador", refs=())
        rid = self.rapido("Cargador", 20000)
        self.assertEqual(self.api.extraccion_productos()["productos"][0]["sugerido"], pid, "sugiere unirlo al que ya existe")
        r = self.api.extraer_productos([{"id": rid, "costo": 8000, "disponible": 1}])
        self.assertIn("Sumar a", r["error"])
        self.assertEqual(self.principal()["productos"], 1)

    def test_venta_con_dos_productos_espera_a_que_ambos_esten(self):
        a, b = self.rapido("Estuche", 30000), self.rapido("Vidrio", 15000)
        self.vender(("rapido", a, 30000, 1), ("rapido", b, 15000, 1))
        r = self.api.extraer_productos([{"id": a, "costo": 10000, "disponible": 0}])
        self.assertEqual((r["ventas"], r["ventas_pendientes"]), (0, 1))
        v = self.api.extraccion_ventas()["ventas"][0]
        self.assertFalse(v["lista"])
        self.assertIn("Vidrio", v["motivo"])
        r = self.api.extraer_productos([{"id": b, "costo": 3000, "disponible": 4}])
        self.assertEqual(r["ventas"], 1)
        with app.conectar() as con:
            self.assertEqual(con.execute("SELECT total, costo FROM ventas").fetchone()[:], (45000, 13000))

    def test_extraer_ventas_de_productos_del_inventario_principal(self):
        pid = self.producto(stock=4)
        with self.en_fecha("2026-12-05T09:00:00"):
            v1 = self.vender(("principal", pid, 14000, 2))
        with self.en_fecha("2026-12-06T09:00:00"):
            v2 = self.vender(("principal", pid, 15000, 2))
        self.assertEqual(self.api.pendientes_rapido()["ventas"], 2)
        rev = {v["id"]: v for v in self.api.extraccion_ventas("2026-12-01", "2026-12-31")["ventas"]}
        self.assertTrue(rev[v1]["lista"] and rev[v2]["lista"])
        self.assertEqual(self.prod(pid)["stock"], 0, "al venderlas en Rápido ya salió el stock")
        r = self.api.extraer_ventas([v2, v1])
        self.assertEqual(r["importadas"], 2, "pasarlas no vuelve a descontar")
        self.assertEqual(self.prod(pid)["stock"], 0)
        self.assertEqual(len(self.api.extraccion_ventas()["ventas"]), 0)

    def test_metricas_y_registro_por_dia(self):
        with self.en_fecha("2026-12-10T09:00:00"):
            a = self.rapido("Estuche", 30000)
            self.vender(("rapido", a, 30000, 2), metodo="Efectivo")
        with self.en_fecha("2026-12-10T18:00:00"):
            vid = self.vender(("rapido", a, 25000, 1))
            self.api.rapido_anular_venta(self.vender(("rapido", a, 30000, 1)))
        with self.en_fecha("2026-12-11T10:00:00"):
            self.rapido("Cable", 10000)
        m = self.api.rapido_resumen("mes", "2026-12-15")
        self.assertEqual((m["totales"]["ventas"], m["totales"]["total"], m["totales"]["unidades"], m["totales"]["registrados"]),
                         (2, 85000, 3, 2), "las anuladas no cuentan")
        self.assertEqual([(x["metodo"], x["total"]) for x in m["metodos"]], [("Efectivo", 60000), ("Nequi", 25000)])
        self.assertEqual(m["top"][0]["nombre"], "Estuche")
        dias = self.api.rapido_registro("mes", "2026-12-15")["dias"]
        self.assertEqual([d["fecha"] for d in dias], ["2026-12-11", "2026-12-10"])
        self.assertEqual((len(dias[1]["ventas"]), dias[1]["n_ventas"], dias[1]["total"]), (3, 2, 85000))
        self.assertEqual([p["nombre"] for p in dias[0]["productos"]], ["Cable"])
        self.assertIn(vid, [v["id"] for v in self.api.rapido_ventas("nequi")])

    def test_registrar_ventas_de_un_dia_pasado(self):
        import datetime as dt
        import datetime as dt
        ayer = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        manana = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        r = self.api.rapido_guardar_producto({"nombre": "Cargador olvidado", "precio": 20000, "fecha": ayer})
        self.assertTrue(r["ok"], r)
        v = self.api.rapido_registrar_venta([{"origen": "rapido", "id": r["id"], "precio": 20000}], "Efectivo", 0, "", ayer)
        self.assertTrue(v["ok"], v)
        dia = self.api.rapido_registro("dia", ayer)["dias"]
        self.assertEqual(len(dia), 1, "el producto y la venta quedan en el día de ayer")
        self.assertEqual(([p["nombre"] for p in dia[0]["productos"]], dia[0]["n_ventas"], dia[0]["total"]), (["Cargador Olvidado"], 1, 20000))
        self.assertEqual(self.api.rapido_registro("dia", dt.date.today().isoformat())["dias"], [], "hoy no aparece nada")
        self.assertIn("todavía no llega", self.api.rapido_registrar_venta([{"origen": "rapido", "id": r["id"]}], "Nequi", 0, "", manana)["error"])
        self.assertFalse(self.api.rapido_guardar_producto({"nombre": "Otro", "precio": 1000, "fecha": "ayer"})["ok"])
        # al pasarlo al inventario, la venta conserva el día de ayer
        self.api.extraer_productos([{"id": r["id"], "costo": 8000, "disponible": 2}])
        self.assertEqual(self.api.resumen("dia", ayer)["totales"]["total"], 20000)


# ------------------------------------------------------------------ actualizador
# ------------------------------------------------------------------ corrector de nombres
class TestCorrector(unittest.TestCase):
    def ver(self, texto, nombre, tipo, refs, **kw):
        r = corrector.interpretar(texto, **kw)
        self.assertEqual((r["nombre"], r["tipo"], r["refs"]), (nombre, tipo, refs), texto)
        return r

    def test_ejemplos_pedidos(self):
        self.ver("estuche silicon a15", "Estuche Silicon A15", "Estuche Silicon", ["A15"])
        r = self.ver("blindado iphone 18", "Vidrio Blindado iPhone 18", "Vidrio Blindado", ["iPhone 18"])
        self.assertEqual(r["agregado"], "Vidrio")

    def test_errores_de_escritura(self):
        r = self.ver("estuhe silicom a15", "Estuche Silicon A15", "Estuche Silicon", ["A15"])
        self.assertEqual(r["correcciones"], [["estuhe", "Estuche"], ["silicom", "Silicon"]])
        self.ver("vidro samsum a25", "Vidrio Samsung A25", "Vidrio", ["Samsung A25"])
        self.ver("ceramico xiomi redmi 12c", "Vidrio Cerámico Xiaomi Redmi 12C", "Vidrio Cerámico", ["Xiaomi Redmi 12C"])
        self.ver("antiespias ifone 14", "Vidrio Antiespía iPhone 14", "Vidrio Antiespía", ["iPhone 14"])
        self.ver("VIDRIOS BLINDADOS A54", "Vidrio Blindado A54", "Vidrio Blindado", ["A54"])

    def test_varias_referencias(self):
        self.ver("vidrio samsung a15 a25 a35", "Vidrio Samsung A15 / Samsung A25 / Samsung A35", "Vidrio",
                 ["Samsung A15", "Samsung A25", "Samsung A35"])
        self.ver("estuche silicon a15/a25, a35", "Estuche Silicon A15 / A25 / A35", "Estuche Silicon", ["A15", "A25", "A35"])
        self.ver("blindado iphone 13 14 y 15 pro max", "Vidrio Blindado iPhone 13 / iPhone 14 / iPhone 15 Pro Max",
                 "Vidrio Blindado", ["iPhone 13", "iPhone 14", "iPhone 15 Pro Max"])
        self.ver("estuche iphone15promax", "Estuche iPhone 15 Pro Max", "Estuche", ["iPhone 15 Pro Max"])
        self.ver("vidrio 9d redmi note 13", "Vidrio 9D Redmi Note 13", "Vidrio 9D", ["Redmi Note 13"])
        self.ver("vidrio a15 a15", "Vidrio A15", "Vidrio", ["A15"])

    def test_productos_sin_referencia(self):
        self.ver("cargador tipo c 20 w", "Cargador Tipo C 20W", "Cargador Tipo C 20W", [])
        self.ver("power bank 10000 mah", "Powerbank 10000 mAh", "Powerbank 10000 mAh", [])
        self.ver("airpods pro", "AirPods Pro", "AirPods Pro", [])

    def test_usa_lo_que_ya_existe_en_el_inventario(self):
        self.ver("vidrio antiespia a12", "Vidrio antiespía A12", "Vidrio antiespía", ["A12"],
                 tipos_conocidos=["Vidrio antiespía"], refs_conocidas=["A12"])
        self.ver("estuche de silicona g22", "Estuche de silicona G22", "Estuche de silicona", ["G22"],
                 tipos_conocidos=["Estuche de silicona"])

    def test_enlaces_en_minuscula_y_numeros_que_no_son_celulares(self):
        self.ver("estuche 360 y9 prime", "Estuche 360 Y9 Prime", "Estuche 360", ["Y9 Prime"])
        self.ver("estuche de silicon para a15", "Estuche de Silicon A15", "Estuche de Silicon", ["A15"])
        self.ver("vidrio para el iphone 15", "Vidrio iPhone 15", "Vidrio", ["iPhone 15"])
        self.ver("forro con tapa del a15", "Forro con Tapa A15", "Forro con Tapa", ["A15"])
        self.ver("cargador de carro", "Cargador de Carro", "Cargador de Carro", [])
        self.ver("nokia 105", "Nokia 105", "", ["Nokia 105"])

    def test_texto_vacio(self):
        self.assertEqual(corrector.interpretar("   ")["nombre"], "")


class TestRapidoCorrector(Base):
    def test_precio_proveedor_opcional_al_registrar(self):
        api = self.api
        sin = api.rapido_guardar_producto({"nombre": "cable lightning", "precio": 15000})
        self.assertIsNone(sin["costo"], "sin precio proveedor también se registra")
        r = api.rapido_guardar_producto({"nombre": "vidrio a15", "precio": 15000, "costo": "4000"})
        self.assertEqual(r["costo"], 4000)
        self.assertIn("mayor", api.rapido_guardar_producto({"nombre": "vidrio a16", "precio": 1000, "costo": 4000})["error"])
        self.assertTrue(api.rapido_guardar_producto({"nombre": "vidrio a16", "precio": 1000, "costo": 4000, "costo_mayor": True})["ok"])
        self.assertFalse(api.rapido_guardar_producto({"nombre": "vidrio a17", "precio": 1000, "costo": "abc"})["ok"])
        p = next(x for x in api.extraccion_productos()["productos"] if x["id"] == r["id"])
        self.assertEqual(p["costo"], 4000, "llega escrito al pasarlo al inventario")
        api.rapido_guardar_producto({"id": r["id"], "nombre": "vidrio a15", "precio": 15000})
        self.assertEqual(next(x for x in api.extraccion_productos()["productos"] if x["id"] == r["id"])["costo"], 4000,
                         "editar sin tocar el precio proveedor lo conserva")

    def test_otras_referencias_se_anaden_aparte_del_nombre(self):
        r = self.api.rapido_guardar_producto({"nombre": "estuche 360 y9 prime", "precio": 20000,
                                              "refs_extra": ["y9 2019", "Y9 Prime", " "]})
        self.assertEqual((r["nombre"], r["tipo"], r["refs"]), ("Estuche 360 Y9 Prime", "Estuche 360", ["Y9 Prime", "Y9 2019"]))
        self.assertEqual(self.api.rapido_referencia("p30 lite")["refs"], ["P30 Lite"])

    def test_registrar_corrige_y_guarda_tipo_y_referencias(self):
        r = self.api.rapido_guardar_producto({"nombre": "blindado ifone 13 14", "precio": 15000})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["nombre"], "Vidrio Blindado iPhone 13 / iPhone 14")
        p = self.api.rapido_productos("", False)["rapidos"][0]
        self.assertEqual((p["nombre"], p["tipo"], p["refs"]), (r["nombre"], "Vidrio Blindado", ["iPhone 13", "iPhone 14"]))
        self.assertIn("Ya está", self.api.rapido_guardar_producto({"nombre": "vidrio blindado iphone 13, 14", "precio": 1})["error"],
                      "escrito distinto pero es el mismo producto")

    def test_dejar_como_lo_escribio(self):
        r = self.api.rapido_guardar_producto({"nombre": "combo navidad", "precio": 50000, "literal": True})
        self.assertEqual(r["nombre"], "combo navidad")
        self.assertEqual(self.api.rapido_productos("", False)["rapidos"][0]["tipo"], "combo navidad")

    def test_buscar_con_errores(self):
        self.api.rapido_guardar_producto({"nombre": "estuche samsung a15", "precio": 20000})
        pid = self.producto(tipo="Vidrio", refs=("Samsung A25",))
        res = self.api.rapido_productos("samsum")
        self.assertEqual([r["nombre"] for r in res["rapidos"]], ["Estuche Samsung A15"])
        self.assertIn(pid, [p["id"] for p in res["principal"]])

    def test_extraer_usa_lo_detectado(self):
        pid = self.producto(tipo="Estuche Silicon", refs=("A15",))
        self.api.rapido_guardar_producto({"nombre": "estuche silicom a15", "precio": 20000})
        nuevo = self.api.rapido_guardar_producto({"nombre": "vidrio iphone 13 14", "precio": 15000})["id"]
        lista = {p["nombre"]: p for p in self.api.extraccion_productos()["productos"]}
        self.assertEqual(lista["Estuche Silicon A15"]["sugerido"], pid, "detecta que ya existe en el inventario")
        v = lista["Vidrio iPhone 13 / iPhone 14"]
        self.assertEqual((v["tipo"], v["refs"], v["sugerido"]), ("Vidrio", ["iPhone 13", "iPhone 14"], None))
        r = self.api.extraer_productos([{"id": nuevo, "tipo": v["tipo"], "refs": v["refs"], "costo": 4000, "disponible": 6}])
        self.assertTrue(r["ok"], r)
        p = self.prod(r["ids"][0])
        self.assertEqual((p["tipo"], p["refs"], p["stock"]), ("Vidrio", ["iPhone 13", "iPhone 14"], 6))


# ------------------------------------------------------------------ errores humanos, deshacer y comprobantes en Rápido
class TestRapidoSeguro(Base):
    def rapido(self, nombre="Estuche iPhone 15", precio=45000):
        r = self.api.rapido_guardar_producto({"nombre": nombre, "precio": precio})
        self.assertTrue(r["ok"], r)
        return r["id"]

    def vender(self, rid, metodo="Nequi", origen="rapido", precio=45000):
        r = self.api.rapido_registrar_venta([{"origen": origen, "id": rid, "precio": precio}], metodo)
        self.assertTrue(r["ok"], r)
        return r["id"]

    def foto(self):
        return app.FOTOS_DIR

    def conteo(self):
        with app.conectar() as con:
            return tuple(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("productos", "ventas", "entradas"))

    def test_no_deja_quitar_un_producto_con_ventas_sin_pasar(self):
        rid = self.rapido()
        vid = self.vender(rid)
        self.assertIn("sin pasar", self.api.rapido_eliminar_producto(rid)["error"])
        # productos quitados con la versión anterior: siguen apareciendo para extraer
        with app.conectar_rapido() as rc:
            rc.execute("UPDATE productos SET activo=0 WHERE id=?", (rid,))
        self.assertEqual([p["id"] for p in self.api.extraccion_productos()["productos"]], [rid])
        self.assertEqual(self.api.pendientes_rapido()["productos"], 1)
        r = self.api.extraer_productos([{"id": rid, "costo": 15000, "disponible": 0}])
        self.assertEqual(r["ventas"], 1, r)
        self.api.rapido_anular_venta(vid)  # ya pasó: no se anula aquí
        rid2 = self.rapido("Cable", 10000)
        self.api.rapido_anular_venta(self.vender(rid2))
        self.assertTrue(self.api.rapido_eliminar_producto(rid2)["ok"], "con sus ventas anuladas sí se puede quitar")

    def test_corrector_respeta_las_referencias_del_inventario(self):
        pid = self.producto(tipo="Vidrio", refs=("A12",))
        r = self.api.rapido_guardar_producto({"nombre": "vidrio samsung a12", "precio": 15000})
        self.assertEqual((r["nombre"], r["refs"]), ("Vidrio A12", ["A12"]))
        self.assertEqual(self.api.extraccion_productos()["productos"][0]["sugerido"], pid)
        self.assertEqual(corrector.interpretar("vidrio note 13")["refs"], ["Note 13"])
        self.assertEqual(corrector.interpretar("vidrio iphone 13", refs_conocidas=["13"])["refs"], ["iPhone 13"],
                         "un número solo no se cambia por otra referencia")

    def test_deshacer_la_ultima_extraccion_de_productos(self):
        pid = self.producto(stock=4)
        antes = self.conteo()
        nuevo, sumar = self.rapido("Estuche A50", 30000), self.rapido("Vidrio A12", 15000)
        self.vender(nuevo, precio=30000)
        self.vender(sumar, precio=15000)
        r = self.api.extraer_productos([{"id": nuevo, "tipo": "Estuche", "refs": ["A50"], "costo": 10000, "disponible": 2},
                                        {"id": sumar, "principal_id": pid, "costo": 3500, "disponible": 3}])
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.prod(pid)["stock"], 4 + 3)
        u = self.api.ultima_extraccion()
        self.assertEqual(u["resumen"], "1 nuevo · 1 sumado · 2 ventas")
        d = self.api.deshacer_extraccion()
        self.assertTrue(d["ok"], d)
        self.assertEqual(self.conteo(), antes, "no queda nada de lo que creó")
        self.assertEqual((self.prod(pid)["stock"], self.prod(pid)["costo"]), (4, 3000), "stock y costo como antes")
        self.assertEqual(self.api.pendientes_rapido(), {"productos": 2, "ventas": 2}, "en Rápido vuelve a quedar por pasar")
        self.assertIsNone(self.api.ultima_extraccion())
        self.assertFalse(self.api.deshacer_extraccion()["ok"])
        r = self.api.extraer_productos([{"id": nuevo, "tipo": "Estuche", "refs": ["A50"], "costo": 11000, "disponible": 2}])
        self.assertTrue(r["ok"] and r["ventas"] == 1, "se puede volver a pasar bien")

    def test_no_deshace_si_despues_hubo_movimientos(self):
        rid = self.rapido("Estuche A50", 30000)
        r = self.api.extraer_productos([{"id": rid, "tipo": "Estuche", "refs": ["A50"], "costo": 10000, "disponible": 5}])
        pid = r["ids"][0]
        self.api.registrar_venta([{"id": pid, "cantidad": 1}], "", "Efectivo")
        self.assertIn("a mano", self.api.deshacer_extraccion()["error"])
        self.assertEqual(self.prod(pid)["stock"], 4)

    def test_deshacer_extraccion_de_ventas(self):
        pid = self.producto(stock=3)
        self.vender(pid, origen="principal", precio=15000)
        self.assertEqual(self.api.extraer_ventas([1])["importadas"], 1)
        self.assertEqual(self.prod(pid)["stock"], 2)
        self.assertTrue(self.api.deshacer_extraccion()["ok"])
        self.assertEqual(self.prod(pid)["stock"], 2, "la venta sigue en Rápido y su stock sigue descontado")
        self.assertEqual(self.api.pendientes_rapido()["ventas"], 1)
        self.assertTrue(self.api.rapido_anular_venta(1)["ok"])
        self.assertEqual(self.prod(pid)["stock"], 3)

    def test_copia_de_seguridad_antes_de_extraer(self):
        rid = self.rapido()
        self.api.extraer_productos([{"id": rid, "costo": 10000, "disponible": 1}])
        copias = list((app.DATA_DIR / "respaldos").iterdir())
        self.assertEqual(len(copias), 1)
        self.assertEqual(sorted(f.name for f in copias[0].iterdir()), ["inventario.db", "rapido.db"])

    def test_comprobante_de_venta_rapida_pasa_con_su_foto(self):
        rid = self.rapido()
        vid = self.vender(rid, metodo="Nequi")
        self.assertEqual(self.api.pedir_comprobante("rapido", vid)["clave"], f"rapido-{vid}")
        movil = self.api.ventas_para_movil()
        self.assertEqual(movil["pedido"]["id"], vid, "el celular abierto recibe el aviso")
        self.assertEqual(movil["ventas"][0]["clave"], f"rapido-{vid}")
        self.assertFalse(self.api.rapido_guardar_comprobante(vid, b"no es jpg")["ok"])
        r = self.api.rapido_guardar_comprobante(vid, JPEG)
        self.assertTrue(r["ok"])
        self.assertIsNone(self.api.estado_pedido(), "al llegar la foto se quita el aviso")
        self.assertEqual(self.api.rapido_ventas()[0]["comprobante"], r["comprobante"])
        self.api.extraer_productos([{"id": rid, "costo": 15000, "disponible": 0}])
        v = self.api.listar_ventas()[0]
        self.assertTrue(v["comprobante"] and v["comprobante"] != r["comprobante"], "pasa con su propia copia de la foto")
        self.assertEqual((self.foto() / v["comprobante"]).read_bytes(), JPEG)
        self.assertEqual([x["clave"] for x in self.api.ventas_para_movil()["ventas"]], [f"principal-{v['id']}"],
                         "en el celular ya sale una sola vez")

    def test_comprobante_tomado_despues_de_pasar_la_venta(self):
        rid = self.rapido()
        vid = self.vender(rid)
        self.api.extraer_productos([{"id": rid, "costo": 15000, "disponible": 0}])
        self.api.rapido_guardar_comprobante(vid, JPEG)
        self.assertTrue(self.api.listar_ventas()[0]["comprobante"], "también llega a la venta del inventario")

    def test_anulada_despues_en_ventas(self):
        rid = self.rapido()
        vid = self.vender(rid)
        self.api.extraer_productos([{"id": rid, "costo": 15000, "disponible": 1}])
        self.api.anular_venta(self.api.listar_ventas()[0]["id"])
        rv = next(v for v in self.api.rapido_ventas() if v["id"] == vid)
        self.assertTrue(rv["anulada_principal"])

    def test_qr_directo_al_comprobante(self):
        self.api.puerto = 8765
        self.assertTrue(self.api.info_movil(None, "rapido-7")["url"].endswith("#comp=rapido-7"))
        self.assertNotIn("#comp=", self.api.info_movil(None, "rapido-7; borrar")["url"])

    def test_el_celular_sube_el_comprobante_rapido(self):
        import json as _json
        import urllib.request
        rid = self.rapido()
        vid = self.vender(rid)
        self.api.iniciar_servidor()
        base = f"http://127.0.0.1:{self.api.puerto}"
        req = urllib.request.Request(f"{base}/api/comprobante?o=rapido&id={vid}", data=JPEG, method="POST",
                                     headers={"X-Token": self.api.token, "Content-Type": "image/jpeg"})
        self.assertTrue(_json.loads(urllib.request.urlopen(req, timeout=5).read())["ok"])
        self.assertTrue(self.api.rapido_ventas()[0]["comprobante"])
        self.api.pedir_comprobante("rapido", vid)
        estado = _json.loads(urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/version-ventas", headers={"X-Token": self.api.token}), timeout=5).read())
        self.assertEqual(estado["pedido"]["clave"], f"rapido-{vid}")


class TestApartados(Base):
    def stock(self, pid):
        return self.prod(pid)["stock"]

    def test_apartado_en_ventas_reserva_el_stock_y_al_entregarlo_es_venta(self):
        pid = self.producto(stock=3, precio=40000, costo=10000)
        api = self.api
        self.assertIn("cliente", api.crear_apartado("principal", [{"id": pid}], 20000, "Efectivo", "")["error"])
        self.assertIn("venta", api.crear_apartado("principal", [{"id": pid}], 40000, "Efectivo", "Ana")["error"], "pagar todo no es apartado")
        self.assertIn("Stock", api.crear_apartado("principal", [{"id": pid, "cantidad": 4}], 1000, "Efectivo", "Ana")["error"])
        r = api.crear_apartado("principal", [{"id": pid}], 20000, "Efectivo", "Ana", "300 123", "la mitad")
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["saldo"], self.stock(pid)), (20000, 2), "el producto queda reservado")
        self.assertEqual(api.resumen("dia")["totales"]["ventas"], 0, "todavía no es venta")
        self.assertFalse(api.abonar_apartado("principal", r["id"], 25000, "Nequi")["ok"], "no más de lo que falta")
        self.assertEqual(api.abonar_apartado("principal", r["id"], 5000, "Nequi")["saldo"], 15000)
        pend = api.listar_apartados()
        self.assertEqual([(a["cliente"], a["abonado"], a["saldo"]) for a in pend], [("Ana", 25000, 15000)])
        self.assertFalse(api.entregar_apartado("principal", r["id"])["ok"], "falta elegir cómo pagó el resto")
        e = api.entregar_apartado("principal", r["id"], "Efectivo")
        self.assertTrue(e["ok"], e)
        self.assertEqual(api.listar_apartados(), [])
        self.assertEqual(self.stock(pid), 2, "no se descuenta dos veces")
        t = api.resumen("dia")["totales"]
        self.assertEqual((t["ventas"], t["total"], t["ganancia"]), (1, 40000, 30000))
        self.assertFalse(api.cancelar_apartado("principal", r["id"])["ok"], "ya se entregó")

    def test_cancelar_devuelve_el_stock(self):
        pid = self.producto(stock=2)
        r = self.api.crear_apartado("principal", [{"id": pid, "cantidad": 2}], 5000, "Nequi", "Luis")
        self.assertEqual(self.stock(pid), 0)
        self.assertFalse(self.api.eliminar_producto(pid)["ok"], "no se borra con un apartado pendiente")
        self.assertTrue(self.api.cancelar_apartado("principal", r["id"])["ok"])
        self.assertEqual((self.stock(pid), self.api.listar_apartados()), (2, []))

    def test_apartado_en_rapido_y_columnas_del_dia(self):
        api = self.api
        with self.en_fecha("2026-12-10T10:00:00"):
            rid = api.rapido_guardar_producto({"nombre": "Audifonos", "precio": 60000})["id"]
            api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 60000}], "Efectivo")
            api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 50000}], "Nequi")
            a = api.crear_apartado("rapido", [{"origen": "rapido", "id": rid, "precio": 60000}], 30000, "Nu", "Sofi")
            self.assertTrue(a["ok"], a)
        self.assertFalse(api.rapido_eliminar_producto(rid)["ok"], "tiene un apartado pendiente")
        with self.en_fecha("2026-12-11T09:00:00"):
            self.assertTrue(api.entregar_apartado("rapido", a["id"], "Efectivo")["ok"])
        dias = {d["fecha"]: d for d in api.rapido_registro("mes", "2026-12-15")["dias"]}
        d10, d11 = dias["2026-12-10"], dias["2026-12-11"]
        self.assertEqual((d10["n_ventas"], d10["efectivo"], d10["transferencias"], d10["total"]), (2, 60000, 80000, 140000),
                         "el abono de 30.000 por Nu entra como transferencia ese día")
        self.assertEqual((d11["n_ventas"], d11["efectivo"], d11["transferencias"], d11["total"]), (1, 30000, 0, 30000),
                         "al entregar: cuenta la venta, pero solo suma la plata del último abono")
        self.assertEqual(d10["por_pasar"], {"productos": 1, "ventas": 2, "desde": "2026-12-10", "hasta": "2026-12-10", "ids": [rid]})
        self.assertEqual(d11["por_pasar"], {"productos": 1, "ventas": 1, "desde": "2026-12-10", "hasta": "2026-12-11", "ids": [rid]},
                         "su venta usa un producto registrado el día 10: hay que pasarlo también")

    def test_ventas_principales_del_dia_en_el_registro_rapido(self):
        import datetime as dt
        import datetime as dt
        ayer = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        pid = self.producto(stock=5, precio=20000)
        r = self.api.registrar_venta([{"id": pid, "cantidad": 1}], "", "Bancolombia", 0, ayer)
        self.assertTrue(r["ok"], r)
        d = self.api.rapido_registro("dia", ayer)["dias"][0]
        self.assertEqual((len(d["principales"]), d["transferencias"], d["total"]), (1, 20000, 20000))
        self.assertEqual(self.api.resumen("dia", ayer)["totales"]["total"], 20000, "queda en Ventas el día de ayer")


class TestUnificar(Base):
    def test_vidrio_a15_de_rapido_se_une_al_vidrio_a15_a25_g30(self):
        api = self.api
        rid = api.rapido_guardar_producto({"nombre": "vidrio a15", "precio": 15000})["id"]
        otro = api.rapido_guardar_producto({"nombre": "estuche a15", "precio": 20000})["id"]
        for _ in range(2):
            api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 15000}], "Efectivo")
        r = api.guardar_producto({"tipo": "Vidrio", "refs": ["A15", "A25", "G30"], "costo": 4000, "precio": 15000, "stock": 6})
        self.assertTrue(r["ok"], r)
        self.assertEqual([c["id"] for c in r["unificar"]], [rid], "solo el vidrio, no el estuche")
        u = api.unificar_rapido(r["id"], [rid], True)
        self.assertEqual((u["unificados"], u["ventas"]), (1, 2))
        self.assertEqual(self.prod(r["id"])["stock"], 6, "el stock contado hoy no cambia")
        self.assertEqual(api.resumen("dia")["totales"]["ventas"], 2, "sus ventas pasan a Ventas")
        self.assertEqual(api.pendientes_rapido(), {"productos": 1, "ventas": 0}, "queda solo el estuche")
        self.assertEqual(api.candidatos_unificar(r["id"]), [])
        self.assertEqual(len(api.listar_productos("vidrio")), 1, "no se creó un vidrio de más")
        d = api.deshacer_extraccion()
        self.assertTrue(d["ok"], d)
        self.assertEqual((self.prod(r["id"])["stock"], api.pendientes_rapido()["ventas"]), (6, 2), "deshacer lo deja como antes")

    def test_agregar_referencia_a_un_producto_viejo_pide_unificar_sin_sumar_stock(self):
        api = self.api
        pid = self.producto(tipo="Vidrio", refs=("A15",), stock=5)
        rid = api.rapido_guardar_producto({"nombre": "vidrio a25", "precio": 15000})["id"]
        api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 15000}], "Nequi")
        r = api.agregar_referencia(pid, "A25")
        self.assertEqual([c["id"] for c in r["unificar"]], [rid])
        api.unificar_rapido(pid, [rid], False)
        self.assertEqual(self.prod(pid)["stock"], 4, "el stock viejo no incluía esa venta: se descuenta")

    def test_otro_tipo_no_se_unifica(self):
        self.api.rapido_guardar_producto({"nombre": "vidrio a15", "precio": 15000})
        r = self.api.guardar_producto({"tipo": "Estuche", "refs": ["A15"], "costo": 1, "precio": 2, "stock": 1})
        self.assertEqual(r["unificar"], [])
        self.assertFalse(self.api.unificar_rapido(r["id"], [1])["ok"])


class TestMetricas(Base):
    def setUp(self):
        super().setUp()
        self.vid = self.producto(tipo="Vidrio", refs=("A15",), costo=3000, precio=15000, stock=50)
        self.est = self.producto(tipo="Estuche", refs=("A15",), costo=12000, precio=20000, stock=50)

    def vender_en(self, iso, pid, cant=1, metodo="Efectivo"):
        with self.en_fecha(iso):
            r = self.api.registrar_venta([{"id": pid, "cantidad": cant}], "", metodo, 0)
        self.assertTrue(r["ok"], r)

    def test_semana_y_horas_pico(self):
        self.vender_en("2026-12-19T16:10:00", self.vid, 2)   # sábado
        self.vender_en("2026-12-19T17:30:00", self.est)
        self.vender_en("2026-12-15T10:00:00", self.vid)      # martes
        r = self.api.resumen("semana", "2026-12-16")
        self.assertEqual(r["etiqueta"], "Semana del 14 al 20 de diciembre 2026")
        self.assertEqual([d["k"] for d in r["serie"]][:2], ["Lun 14", "Mar 15"])
        self.assertEqual(r["serie"][5]["v"], 50000)
        m = self.api.metricas("semana", "2026-12-16")
        self.assertEqual((m["franja"]["desde"], m["franja"]["total"]), (16, 50000))
        self.assertEqual((m["mejor_dia"]["dia"], m["semana"][5]["total"]), ("Sábado", 50000))
        tipos = {t["tipo"]: t for t in m["tipos"]}
        self.assertEqual((tipos["Vidrio"]["unidades"], tipos["Vidrio"]["ganancia"], tipos["Vidrio"]["margen"]), (3, 36000, 80.0))
        self.assertTrue(tipos["Vidrio"]["estrella"])
        self.assertFalse(tipos["Estuche"]["estrella"], "vende pero deja poco margen")

    def test_meta_mensual_y_plan(self):
        hoy = app.dt.date.today()
        mes = hoy.strftime("%Y-%m")
        m = self.api.meta_mes()
        self.assertEqual((m["meta"], m["meta_propia"]), (14_000_000, False), "la meta inicial es 14 millones")
        self.assertTrue(self.api.guardar_meta(mes, 10_000_000)["ok"])
        self.assertFalse(self.api.guardar_meta(mes, 0)["ok"])
        self.vender_en(hoy.isoformat() + "T11:00:00", self.vid, 10)   # 150.000
        rid = self.api.rapido_guardar_producto({"nombre": "cable lightning", "precio": 50000})["id"]
        self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 50000}], "Nequi")
        m = self.api.meta_mes()
        self.assertEqual((m["meta"], m["vendido"], m["rapido"], m["ganancia"]), (10_000_000, 200000, 50000, 120000))
        self.assertEqual(m["margen"], 80.0, "el margen solo con lo que tiene costo")
        self.assertEqual(m["falta"], 9_800_000)
        self.assertAlmostEqual(sum(d["plan"] for d in m["dias"]), 10_000_000, delta=1)
        self.assertAlmostEqual(sum(s["meta"] for s in m["semanas"]), 10_000_000, delta=1)
        self.assertAlmostEqual(sum(d["ajustado"] for d in m["dias"]), 9_800_000, delta=1)
        self.assertEqual(m["dias_restantes"], m["dias_mes"] - hoy.day + 1)
        self.assertTrue(any(c["t"] == "Cuánto vender" for c in m["consejos"]))
        siguiente = (hoy.replace(day=1) + app.dt.timedelta(days=32)).replace(day=1).isoformat()
        self.assertEqual(self.api.meta_mes(siguiente)["meta"], 10_000_000, "un mes sin meta usa la última que se puso")

    def test_sugerencias_de_stock(self):
        hoy = app.dt.date.today().isoformat()
        self.vender_en(hoy + "T12:00:00", self.vid, 46)   # quedan 4: se acaba ya
        rid = self.api.rapido_guardar_producto({"nombre": "audifonos bluetooth", "precio": 40000})["id"]
        self.api.rapido_registrar_venta([{"origen": "rapido", "id": rid, "precio": 40000, "cantidad": 3}], "Efectivo")
        s = self.api.sugerencias_stock()
        v = next(p for p in s["productos"] if p["id"] == self.vid)
        self.assertTrue(v["urgente"])
        self.assertGreater(v["pedir"], 0)
        self.assertEqual(s["productos"][0]["id"], self.vid, "lo urgente va primero")
        self.assertEqual(s["sin_inventario"][0]["nombre"], "Audífonos Bluetooth")


class TestActualizador(unittest.TestCase):
    def test_comparar_versiones(self):
        self.assertGreater(app._version_tuple("v1.2.1"), app._version_tuple("1.2.0"))
        self.assertGreater(app._version_tuple("v1.10.0"), app._version_tuple("v1.9.9"))

    def test_script_espera_al_proceso_y_reintenta(self):
        s = app.script_actualizacion(Path(r"C:\A B\Inventario_nuevo.exe"), Path(r"C:\A B\Inventario.exe"), 4321)
        self.assertIn('"PID eq 4321"', s)
        self.assertIn(r'move /y "C:\A B\Inventario_nuevo.exe" "C:\A B\Inventario.exe"', s)
        self.assertIn(r"%SystemRoot%\System32\find.exe", s)  # no depende del PATH
        self.assertIn('start "" "C:\\A B\\Inventario.exe"', s)
        self.assertIn("geq 60 goto fallo", s)

    @unittest.skipUnless(os.name == "nt", "solo en Windows")
    def test_reemplaza_el_exe_aunque_siga_bloqueado_unos_segundos(self):
        with tempfile.TemporaryDirectory(prefix="upd prueba ", ignore_cleanup_errors=True) as tmp:
            d = Path(tmp)
            exe, nuevo, abierto = d / "Inventario.exe", d / "Inventario_nuevo.exe", d / "abierto.txt"
            exe.write_bytes(b"VIEJO")
            nuevo.write_bytes(b"NUEVO")
            # simula el lanzador del .exe, que mantiene el archivo bloqueado 4 s después de cerrar la app
            bloqueo = subprocess.Popen([sys.executable, "-c", f"import time; f=open(r'{exe}','rb'); time.sleep(4)"])
            time.sleep(0.5)
            script = app.script_actualizacion(nuevo, exe, bloqueo.pid).replace(
                f'start "" "{exe}"', f'echo si > "{abierto}"')
            bat = d / "actualizar.bat"
            bat.write_text(script, encoding="mbcs")
            proc = subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000, cwd=str(d))
            proc.wait(timeout=30)
            bloqueo.wait(timeout=10)
            self.assertEqual(exe.read_bytes(), b"NUEVO")
            self.assertFalse(nuevo.exists())
            self.assertTrue(abierto.exists(), "vuelve a abrir la app")
            self.assertIn("Listo", (d / "actualizar.log").read_text(encoding="mbcs"))


if __name__ == "__main__":
    unittest.main()


class TestRegistrosYReportes(Base):
    def test_reportes_cuentan_lo_vendido_en_rapido(self):
        a = self.api.guardar_producto({"tipo": "Vidrio", "refs": ["A15"], "costo": 3000, "precio": 15000, "stock": 5})["id"]
        r = self.api.rapido_guardar_producto({"nombre": "popsocket", "precio": 12000})["id"]
        self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Nequi")
        self.api.rapido_registrar_venta([{"origen": "rapido", "id": r, "precio": 12000}], "Efectivo")
        self.api.registrar_venta([{"id": a, "cantidad": 1}], "", "Efectivo")
        t = self.api.resumen("dia")["totales"]
        self.assertEqual((t["ventas"], t["total"], t["unidades"]), (3, 42000, 3))
        # la ganancia solo con lo que tiene precio proveedor: 2 vidrios × 12.000
        self.assertEqual(t["ganancia"], 24000)
        self.assertEqual(t["rapido"]["sin_costo"], 1)
        # el tablero de Inicio no cuenta lo rápido dos veces
        tb = self.api.tablero()
        self.assertEqual(tb["dia"]["total"] + tb["rapido"]["total"], 42000)

    def test_bitacora_del_dia(self):
        a = self.api.guardar_producto({"tipo": "Vidrio", "refs": ["A15"], "costo": 3000, "precio": 15000, "stock": 5})["id"]
        v = self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Nequi")
        self.api.rapido_guardar_comprobante(v["id"], b"\xff\xd8foto")
        self.api.crear_gasto("Almuerzo", 10000)
        self.api.guardar_producto({"id": a, "tipo": "Vidrio", "refs": ["A15"], "costo": 3000, "precio": 16000})
        import datetime as dt
        ayer = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        self.assertTrue(self.api.entrada_stock(a, 4, 2500, "llegó", ayer)["ok"])
        self.assertFalse(self.api.entrada_stock(a, "diez")["ok"])
        self.assertFalse(self.api.entrada_stock(a, 3, None, "", "2999-01-01")["ok"])
        b = self.api.bitacora("mes")
        hoy, ay = b["dias"][0], next(d for d in b["dias"] if d["fecha"] == ayer)
        self.assertEqual(hoy["ventas"][0]["origen"], "rapido")
        self.assertEqual(len(hoy["comprobantes"]), 1)
        self.assertTrue(hoy["comprobantes"][0]["hora"])
        self.assertEqual((hoy["total"], hoy["gastado"], hoy["queda"]), (15000, 10000, 5000))
        self.assertTrue(any("precio $15.000 → $16.000" in c["texto"] for c in hoy["cambios"]))
        self.assertEqual(ay["ingresos"][0]["cantidad"], 4)
        self.assertEqual(self.api.listar_productos("")[0]["stock"], 8)


class TestFranjas(Base):
    def test_franja_de_cada_hora(self):
        self.assertEqual([app.franja_de(f"2026-12-24T{h:02d}:10:00") for h in (0, 3, 5, 7, 9, 10, 12, 13, 15, 17, 18, 20, 21, 23)],
                         ["0-1", "1-4", "4-7", "7-10", "7-10", "10-13", "10-13", "13-15", "15-18", "15-18", "18-21", "18-21", "21-24", "21-24"])
        # las de temprano y de noche solo salen si hubo ventas en ellas
        fr = app.por_franjas([{"fecha": "2026-12-24T07:30:00", "total": 5000}, {"fecha": "2026-12-24T23:00:00", "total": 8000}])
        self.assertEqual([f["corta"] for f in fr], ["7–10", "10–1", "1–3", "3–6", "6–9", "9–12"])
        self.assertEqual((fr[0]["total"], fr[-1]["total"], fr[-1]["etiqueta"]), (5000, 8000, "9 p. m. – 12 a. m."))
        self.assertEqual(len(app.por_franjas([])), 4)

    def test_venta_anotada_tarde_queda_en_su_franja(self):
        a = self.producto("Vidrio", ["A15"], stock=10)
        ayer = (app.dt.date.today() - app.dt.timedelta(days=1)).isoformat()
        r = self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Efectivo", fecha=ayer, franja="13-15")
        self.assertTrue(r["ok"])
        with app.conectar_rapido() as rc:
            self.assertEqual(rc.execute("SELECT fecha FROM ventas WHERE id=?", (r["id"],)).fetchone()[0], f"{ayer}T14:00:00")
        fr = {f["k"]: f for f in self.api.resumen("dia", ayer)["franjas"]}
        self.assertEqual((fr["13-15"]["total"], fr["13-15"]["ventas"]), (15000, 1))
        self.assertEqual(len(fr), 4)
        # una franja que no existe, o que hoy todavía no llega, no se acepta
        self.assertFalse(self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Efectivo", franja="9-11")["ok"])
        with mock.patch.object(app.dt, "datetime", wraps=app.dt.datetime) as fake:
            fake.now.return_value = app.dt.datetime.combine(app.dt.date.today(), app.dt.time(11, 0))
            self.assertFalse(self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000}], "Efectivo", franja="18-21")["ok"])



class TestTiposConVender(Base):
    def test_tipos_cuentan_vender_y_lo_sin_registrar_va_aparte(self):
        a = self.producto("Vidrio", ["A15"], costo=3000, precio=15000, stock=10)
        r = self.api.rapido_guardar_producto({"nombre": "popsocket", "precio": 12000})["id"]
        self.api.rapido_registrar_venta([{"origen": "principal", "id": a, "precio": 15000, "cantidad": 2}], "Efectivo")
        self.api.rapido_registrar_venta([{"origen": "rapido", "id": r, "precio": 12000}], "Efectivo")
        m = self.api.metricas("dia")
        vidrio = next(t for t in m["tipos"] if t["tipo"] == "Vidrio")
        self.assertEqual((vidrio["unidades"], vidrio["total"], vidrio["ganancia"], vidrio["de_rapido"]), (2, 30000, 24000, 2))
        self.assertEqual([(x["nombre"], x["unidades"]) for x in m["sin_registrar"]], [("PopSocket", 1)])
        # al pasar el producto rápido al inventario, cuenta en su tipo (azul) y sale de «sin registrar»
        with app.conectar_rapido() as rc:
            rc.execute("UPDATE productos SET principal_id=? WHERE id=?", (a, r))
        m = self.api.metricas("dia")
        self.assertEqual(m["sin_registrar"], [])
        self.assertEqual(next(t for t in m["tipos"] if t["tipo"] == "Vidrio")["unidades"], 3)


class TestIconoSCMoviltec(unittest.TestCase):
    """El ícono 3D de SC Móvil Tec: .exe, pestaña, menú y celular."""

    UI = Path(__file__).resolve().parent.parent / "src" / "ui"

    def test_archivos_del_icono(self):
        ico = (self.UI / "icono.ico").read_bytes()
        self.assertEqual(ico[:4], b"\x00\x00\x01\x00")          # .ico de verdad (el .exe lo usa)
        self.assertGreaterEqual(int.from_bytes(ico[4:6], "little"), 4)  # varios tamaños
        for f in ("logo.png", "icono.png", "icono-180.png"):
            self.assertEqual((self.UI / f).read_bytes()[:8], b"\x89PNG\r\n\x1a\n", f)
        html = (self.UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="icono.ico"', html)
        self.assertIn('<img src="logo.png"', html)

    def test_el_celular_recibe_el_icono_y_nada_mas(self):
        import urllib.request, urllib.error
        import servidor
        with tempfile.TemporaryDirectory() as d:
            puerto = servidor.iniciar(None, Path(d), self.UI, "tok", 18765)
            base = f"http://127.0.0.1:{puerto}"
            for ruta, tipo in (("/icono.ico", "image/x-icon"), ("/icono-180.png", "image/png"), ("/logo.png", "image/png"),
                               ("/iconos.js", "text/javascript; charset=utf-8")):   # el celular usa el logo y los iconos del PC
                with urllib.request.urlopen(base + ruta, timeout=5) as r:
                    self.assertEqual(r.headers["Content-Type"], tipo)
                    self.assertEqual(r.read(), (self.UI / ruta[1:]).read_bytes())
            with urllib.request.urlopen(base + "/", timeout=5) as r:
                self.assertIn(b'href="/icono-180.png"', r.read())
            for ruta in ("/app.js", "/estilos.css", "/../app.py", "/celular/index.html", "/api/v1/hoy"):
                with self.assertRaises(urllib.error.HTTPError, msg=ruta):
                    urllib.request.urlopen(base + ruta, timeout=5)


class TestPantalla(unittest.TestCase):
    def test_no_hay_funciones_repetidas_entre_archivos(self):
        """Dos archivos con la misma función: la última tapa a la otra y sus botones dejan de funcionar."""
        import re
        vistos = {}
        for js in sorted((Path(__file__).resolve().parent.parent / "src" / "ui").glob("*.js")):
            for m in re.finditer(r"^(?:async )?function ([A-Za-z0-9_]+)|^(?:const|let) ([A-Za-z0-9_]+) =", js.read_text(encoding="utf-8"), re.M):
                nombre = m.group(1) or m.group(2)
                self.assertNotIn(nombre, vistos, f"«{nombre}» está en {vistos.get(nombre)} y en {js.name}")
                vistos[nombre] = js.name



class TestDeudas(Base):
    """Deudas y gastos fijos: validación, pagos y abonos, fotos, pausar y eliminar sin perder nada."""

    def deuda(self, **extra):
        d = {"nombre": "Arriendo del local", "categoria": "Arriendo", "monto": 900000, "frecuencia": "mensual", "dia_pago": 5, **extra}
        r = self.api.guardar_deuda(d)
        self.assertTrue(r["ok"], r)
        return r["id"]

    def una(self, did):
        return next(d for d in self.api.deudas_lista()["deudas"] if d["id"] == did)

    def test_valida_lo_que_llega(self):
        malas = [({"nombre": "", "monto": 1, "dia_pago": 5}, "Escribe qué es"),
                 ({"nombre": "Luz", "monto": -1, "dia_pago": 5}, "negativo"),
                 ({"nombre": "Luz", "monto": "x", "dia_pago": 5}, "valor"),
                 ({"nombre": "Luz", "monto": 1, "frecuencia": "semanal"}, "cada mes"),
                 ({"nombre": "Luz", "monto": 1, "frecuencia": "mensual", "dia_pago": 32}, "1 a 31"),
                 ({"nombre": "Luz", "monto": 1, "frecuencia": "mensual"}, "día del mes"),
                 ({"nombre": "Luz", "monto": 1, "frecuencia": "unica", "vence": "mañana"}, "fecha"),
                 ({"nombre": "Luz", "monto": 1, "dia_pago": 5, "aviso_dias": 99}, "aviso")]
        for d, error in malas:
            r = self.api.guardar_deuda(d)
            self.assertFalse(r["ok"], d)
            self.assertIn(error, r["error"], d)
        self.assertEqual(self.api.deudas_lista()["deudas"], [])
        did = self.deuda(categoria="Inventada", aviso_dias="")
        d = self.una(did)
        self.assertEqual((d["categoria"], d["aviso_dias"], d["desde"]), ("Otro", 5, app.dt.date.today().isoformat()))

    def test_ya_pagado_este_mes_cuenta_desde_el_proximo(self):
        with mock.patch.object(app.dt, "date", wraps=app.dt.date) as fecha:
            fecha.today.return_value = app.dt.date(2026, 12, 25)
            v = app.validar_deuda({"nombre": "Luz", "monto": 1, "dia_pago": 28, "ya_pagado": True})
        self.assertEqual(v["desde"], "2027-01-01")

    def test_pagos_y_abonos(self):
        did = self.deuda(monto=120000)
        r = self.api.pagar_deuda(did, 50000, "2026-12", "Efectivo")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["abono"])
        self.assertEqual(r["falta"], 70000)
        self.assertIn("Solo faltan $70.000", self.api.pagar_deuda(did, 80000, "2026-12")["error"])
        for periodo in ("2026-13", "unica", "", "12-2026"):
            self.assertIn("Periodo", self.api.pagar_deuda(did, 1000, periodo)["error"])
        self.assertIn("mayor que 0", self.api.pagar_deuda(did, 0, "2026-12")["error"])
        import base64
        r = self.api.pagar_deuda(did, 70000, "2026-12", "Transferencia", "data:image/jpeg;base64," + base64.b64encode(JPEG).decode())
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["abono"])
        self.assertIn("completo", self.api.pagar_deuda(did, 1, "2026-12")["error"])
        pagos = self.una(did)["pagos"]
        self.assertEqual([p["monto"] for p in pagos], [50000, 70000])
        self.assertTrue((app.FOTOS_DIR / pagos[1]["foto"]).is_file())
        # un pago anotado mal se quita y vuelve a quedar pendiente
        self.assertTrue(self.api.anular_pago_deuda(pagos[0]["id"])["ok"])
        self.assertEqual(self.api.pagar_deuda(did, 50000, "2026-12")["falta"], 0)
        self.assertFalse(self.api.anular_pago_deuda(pagos[0]["id"])["ok"])

    def test_pago_unico_y_foto_que_no_es_jpeg(self):
        did = self.deuda(nombre="Préstamo de Juan", categoria="Préstamo", frecuencia="unica", monto=2000000, vence="2027-03-01", dia_pago=None)
        self.assertEqual(self.una(did)["vence"], "2027-03-01")
        self.assertIn("Periodo", self.api.pagar_deuda(did, 1000, "2026-12")["error"])
        self.assertIn("JPEG", self.api.pagar_deuda(did, 1000, "unica", "Efectivo", b"PNG...")["error"])
        self.assertEqual(self.una(did)["pagos"], [])
        self.assertTrue(self.api.pagar_deuda(did, 500000, "unica")["ok"])

    def test_no_baja_el_valor_por_debajo_de_lo_abonado_ni_cambia_la_frecuencia(self):
        did = self.deuda(monto=100000)
        self.api.pagar_deuda(did, 80000, "2026-12")
        self.assertIn("no puede ser menor", self.api.guardar_deuda({"id": did, "nombre": "Arriendo", "monto": 50000, "dia_pago": 5})["error"])
        self.assertIn("un solo pago", self.api.guardar_deuda({"id": did, "nombre": "Arriendo", "monto": 100000, "frecuencia": "unica"})["error"])
        r = self.api.guardar_deuda({"id": did, "nombre": "Arriendo local 2", "monto": 110000, "dia_pago": 10, "activa": False})
        self.assertTrue(r["ok"], r)
        d = self.una(did)
        self.assertEqual((d["nombre"], d["monto"], d["dia_pago"], d["activa"]), ("Arriendo local 2", 110000, 10, False))

    def test_fotos_y_eliminar_sin_perder_los_pagos(self):
        did = self.deuda()
        f = self.api.guardar_foto_deuda(did, JPEG)
        self.assertTrue(f["ok"], f)
        self.assertFalse(self.api.guardar_foto_deuda(did, b"no")["ok"])
        self.assertEqual(len(self.una(did)["fotos"]), 1)
        self.assertTrue(self.api.borrar_foto_deuda(f["id"])["ok"])
        self.assertFalse((app.FOTOS_DIR / f["archivo"]).exists())
        self.api.pagar_deuda(did, 900000, "2026-12")
        self.assertTrue(self.api.borrar_deuda(did)["ok"])
        self.assertEqual(self.api.deudas_lista()["deudas"], [])
        with app.conectar() as con:   # queda en la base, marcada, con su pago
            self.assertEqual(con.execute("SELECT borrado FROM deudas WHERE id=?", (did,)).fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM deuda_pagos WHERE deuda_id=?", (did,)).fetchone()[0], 1)
        self.assertFalse(self.api.borrar_deuda(did)["ok"])
        self.assertFalse(self.api.pagar_deuda(did, 1, "2027-01")["ok"])

    def test_resumen_del_mes_e_inicio(self):
        self.producto(stock=10)
        hoy = app.dt.date.today().isoformat()
        self.api.crear_gasto("Almuerzo", 12000)
        did = self.deuda()
        r = self.api.deudas_lista()
        self.assertEqual(r["mes"]["desde"], hoy[:8] + "01")
        self.assertEqual(r["mes"]["gastos"], 12000)
        self.assertEqual(r["categorias"], app.CATEGORIAS_DEUDA)
        self.assertEqual([d["id"] for d in self.api.tablero()["deudas_fijas"]], [did])

    def test_recordatorio_una_vez_por_dia(self):
        claves = ["deuda:1:2026-12:2026-12-25", "deuda:2:2026-12:2026-12-25"]
        self.assertEqual(self.api.deudas_avisos_nuevos(claves), claves)
        self.assertEqual(self.api.deudas_avisos_nuevos(claves + ["deuda:1:2026-12:2026-12-26"]), ["deuda:1:2026-12:2026-12-26"])

    def test_no_toca_reportes_ni_registros(self):
        import json
        import re
        foto = lambda: re.sub(r'"id_mov": \d+', "", json.dumps((self.api.resumen("mes"), self.api.bitacora("mes")), sort_keys=True))  # id_mov es un contador
        self.producto(stock=10)
        antes = foto()
        did = self.deuda()
        self.api.pagar_deuda(did, 900000, app.dt.date.today().strftime("%Y-%m"))
        self.assertEqual(foto(), antes)

    def test_calculos_en_node(self):
        """Las pruebas de deudas-datos.js (si Node está instalado)."""
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("Node no está instalado")
        r = subprocess.run([node, "--test", str(RAIZ / "tests" / "deudas.test.js")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestReferenciasEnVender(Base):
    def test_busca_y_muestra_todas_las_referencias(self):
        r = self.api.rapido_guardar_producto({"nombre": "lente de camara 17 pro max", "precio": 20000,
                                              "refs_extra": ["16 pro", "16 pro max", "18 pro max", "14 pro max"]})
        self.assertTrue(r["ok"])
        for q in ("lente 16 pro max", "14 pro max", "lente camara 18 pro max", "17 pro max"):
            res = self.api.rapido_productos(q, False)["rapidos"]
            self.assertEqual([x["id"] for x in res], [r["id"]], q)
            self.assertEqual(len(res[0]["refs_todas"]), 5)
        self.assertEqual(self.api.rapido_productos("lente 15 pro", False)["rapidos"], [])

    def test_referencias_agregadas_en_el_inventario_tambien_sirven_en_vender(self):
        r = self.api.rapido_guardar_producto({"nombre": "lente de camara 17 pro max", "precio": 20000})["id"]
        a = self.producto("Lente de Cámara", ["17 Pro Max"], stock=5)
        with app.conectar_rapido() as rc:   # ya pasó al inventario
            rc.execute("UPDATE productos SET principal_id=? WHERE id=?", (a, r))
        self.assertTrue(self.api.agregar_referencia(a, "16 Pro Max")["ok"])
        res = self.api.rapido_productos("lente 16 pro max")
        self.assertEqual([x["id"] for x in res["rapidos"]], [r])
        self.assertIn("16 Pro Max", res["rapidos"][0]["refs_todas"])
        # el del inventario trae sus referencias para mostrarlas
        b = self.producto("Vidrio", ["A15", "A16"], stock=3)
        pri = self.api.rapido_productos("vidrio a16")["principal"]
        self.assertEqual(pri[0]["refs_todas"], ["A15", "A16"])


# ------------------------------------------------------------------ pasar un día grande de Rápido al inventario
class TestPasarDiaGrande(Base):
    """Un día de 30+ ventas (≈ $1.500.000): productos nuevos sin stock, algunos que ya existen con poco stock,
    con ubicación y foto. Si algo falla a la mitad, nada cambia."""

    NOMBRES = ["Popsocket gato", "Estuche magsafe 15", "Audífonos bluetooth", "Correa reloj", "Soporte carro",
               "Cargador inalambrico", "Lápiz táctil", "Memoria 64GB", "Cable lightning", "Funda tablet",
               "Anillo soporte", "Mini parlante", "Hidrogel", "Power bank 10000", "Adaptador OTG",
               "Kit limpieza", "vidrio antiespia a15"]

    def armar_dia(self):
        with self.en_fecha("2026-12-01T09:00:00"):
            self.existente = self.producto("Vidrio antiespía", ("A15",), costo=4000, precio=20000, stock=2, ubicacion="A1")
            self.otro = self.producto("Cargador 20W", (), costo=9000, precio=30000, stock=1)
        with self.en_fecha("2026-12-20T08:00:00"):
            self.rids = [self.api.rapido_guardar_producto({"nombre": n, "precio": 40000 + 5000 * (k % 5)})["id"]
                         for k, n in enumerate(self.NOMBRES)]
        self.total = 0
        for k in range(32):
            rid = self.rids[k % len(self.rids)]
            items = [{"origen": "rapido", "id": rid, "precio": 45000, "cantidad": 1 + (k % 3 == 0)}]
            if k == 4:
                items.append({"origen": "principal", "id": self.otro, "precio": 30000})
            with self.en_fecha(f"2026-12-20T{9 + k // 3:02d}:{(k % 3) * 20:02d}:00"):
                r = self.api.rapido_registrar_venta(items, "Efectivo" if k % 2 else "Nequi", 5000 if k % 8 == 0 else 0, fecha="2026-12-20")
            self.assertTrue(r["ok"], r)
            self.total += r["total"]
        self.assertGreaterEqual(self.total, 1_500_000)

    def lista(self):
        dia = next(d for d in self.api.rapido_registro("mes", "2026-12-20")["dias"] if d["fecha"] == "2026-12-20")
        prods = self.api.extraccion_productos(dia["por_pasar"]["desde"], dia["por_pasar"]["hasta"])["productos"]
        self.assertEqual(len(prods), len(self.NOMBRES))
        out = []
        for j, p in enumerate(prods):
            it = {"id": p["id"], "costo": 15000, "disponible": 2 if j % 5 == 0 else 0, "ubicacion": f"b{j % 9 + 1}"}
            if p["sugerido"]:
                it["principal_id"] = p["sugerido"]
            else:
                it.update(tipo=p["tipo"], refs=p["refs"], precio=p["precio"], foto="data:image/jpeg;base64,/9j/4AAQSkZJRgAB")
            out.append(it)
        return out

    def volcado(self):
        out = {}
        for c, n in ((app.conectar, "inv"), (app.conectar_rapido, "rap")):
            with c() as con:
                for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                    out[f"{n}.{t}"] = [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY rowid")]
        out["fotos"] = sorted(p.name for p in app.FOTOS_DIR.glob("*")) if app.FOTOS_DIR.exists() else []
        return out

    def test_pasa_todo_cuadrado_con_ubicacion_y_foto(self):
        self.armar_dia()
        lista = self.lista()
        self.assertEqual(sum(1 for x in lista if x.get("principal_id")), 1, "el vidrio A15 se suma al que ya existe")
        r = self.api.extraer_productos(lista)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["creados"], r["sumados"], r["ventas"], r["ventas_pendientes"]), (16, 1, 32, 0))
        with app.conectar() as con:
            n, total = con.execute("SELECT COUNT(*), SUM(total) FROM ventas WHERE anulada=0").fetchone()
            self.assertEqual((n, total), (32, self.total), "todas las ventas, con su plata exacta")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM productos WHERE stock < 0").fetchone()[0], 0)
        self.assertEqual(self.api.pendientes_rapido(), {"productos": 0, "ventas": 0})
        enlace = {p["id"]: p["principal_id"] for p in self.api.rapido_productos("", False)["rapidos"]}
        for it in lista:
            p = self.prod(enlace[it["id"]])
            if it.get("principal_id"):
                self.assertEqual((p["stock"], p["ubicacion"]), (2 + it["disponible"], "A1"),
                                 "al sumar: su stock + lo que queda; conserva su ubicación")
            else:
                self.assertEqual(p["stock"], it["disponible"], p["nombre_completo"])
                self.assertEqual(p["ubicacion"], it["ubicacion"].upper())
                self.assertTrue(p["foto"] and (app.FOTOS_DIR / p["foto"]).is_file())
        self.assertEqual(self.prod(self.otro)["stock"], 0, "el del inventario vendido en Rápido no se descuenta dos veces")
        self.assertTrue(list((app.DATA_DIR / "respaldos").glob("*antes-de-extraer/inventario.db")), "queda copia de seguridad")

    def test_si_falla_a_la_mitad_no_cambia_nada(self):
        self.armar_dia()
        lista = self.lista()
        antes = self.volcado()
        original, n = app.Api._entrada, {"k": 0}
        def falla(api, *a, **k):
            n["k"] += 1
            if n["k"] == 9:
                raise OSError("disco lleno")
            return original(api, *a, **k)
        with mock.patch.object(app.Api, "_entrada", falla):
            r = self.api.extraer_productos(lista)
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("restaurado"), r)
        self.assertIn("No se cambió nada", r["error"])
        self.assertEqual(self.volcado(), antes, "inventario, Rápido y fotos quedan exactamente como estaban")
        self.assertTrue(self.api.extraer_productos(lista)["ok"], "y luego se puede pasar normal")

    def test_falla_al_pasar_las_ventas_tambien_vuelve_atras(self):
        self.armar_dia()
        lista = self.lista()
        antes = self.volcado()
        with mock.patch.object(app.Api, "_revisar_venta_rapida", side_effect=sqlite3_error()):
            r = self.api.extraer_productos(lista)
        self.assertTrue(r.get("restaurado"), r)
        self.assertEqual(self.volcado(), antes)

    def test_ubicacion_o_foto_mal_no_pasa_nada(self):
        self.armar_dia()
        lista = self.lista()
        antes = self.volcado()
        lista[-1]["ubicacion"] = "zz"
        r = self.api.extraer_productos(lista)
        self.assertIn("Ubicación", r["error"])
        lista[-1]["ubicacion"] = "B2"
        nuevo = next(x for x in lista if not x.get("principal_id"))
        nuevo["foto"] = "data:image/png;base64,iVBORw0KGgo="
        self.assertIn("JPEG", self.api.extraer_productos(lista)["error"])
        self.assertEqual(self.volcado(), antes, "valida todo antes de tocar nada")

    def test_sin_copia_de_seguridad_no_se_pasa(self):
        self.armar_dia()
        antes = self.volcado()
        with mock.patch.object(app.Api, "_respaldar", return_value=None):
            r = self.api.extraer_productos(self.lista())
        self.assertIn("copia de seguridad", r["error"])
        self.assertEqual(self.volcado(), antes)

    def test_deshacer_deja_el_inventario_como_antes(self):
        self.armar_dia()
        antes = self.volcado()
        self.assertTrue(self.api.extraer_productos(self.lista())["ok"])
        self.assertTrue(self.api.deshacer_extraccion()["ok"])
        despues = self.volcado()
        sin_fecha = lambda filas: [f[:11] + f[12:] for f in filas]   # «actualizado» cambia, el resto no
        self.assertEqual(sin_fecha(despues["inv.productos"]), sin_fecha(antes["inv.productos"]))
        for t in ("inv.ventas", "inv.venta_items", "inv.entradas", "inv.tipos", "inv.referencias", "inv.producto_refs", "fotos"):
            self.assertEqual(despues[t], antes[t], t)
        self.assertEqual(self.api.pendientes_rapido()["ventas"], 32, "todo vuelve a quedar por pasar en Rápido")


def sqlite3_error():
    import sqlite3
    return sqlite3.OperationalError("database is locked")


class TestCelulares(Base):
    """Celulares emparejados: nombre y rol, el rol lo hace cumplir el servidor, sin duplicados,
    ventas al mismo tiempo, desconectar al instante, el QR viejo y el contrato de resumen."""

    def setUp(self):
        super().setUp()
        self.api.iniciar_servidor()
        self.base = f"http://127.0.0.1:{self.api.puerto}"

    def pedir(self, ruta, token=None, datos=None, metodo=None, headers=None, crudo=None):
        import json as _json, urllib.request, urllib.error
        h = dict(headers or {})
        if token:
            h["Authorization"] = "Bearer " + token
        cuerpo = crudo if crudo is not None else (_json.dumps(datos).encode() if datos is not None else None)
        if datos is not None:
            h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + ruta, data=cuerpo, headers=h, method=metodo or ("POST" if cuerpo is not None else "GET"))
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, _json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, _json.loads(e.read() or b"null")

    def emparejar(self, nombre="Laura", rol="vendedora"):
        c = self.api.celular_codigo(nombre, rol)
        self.assertTrue(c["ok"], c)
        self.assertRegex(c["codigo"], r"^\d{6}$")
        self.assertIn(f"/m#par={c['codigo']}", c["url"])
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 200, r)
        self.assertGreaterEqual(len(r["token"]), 43, "token de 256 bits")
        return r["token"], r["dispositivo"]["id"]

    def test_el_celular_recibe_el_icono_del_tipo_y_el_tema_del_pc(self):
        self.assertTrue(self.api.guardar_producto({"tipo": "Audífonos bluetooth", "refs": [], "precio": 50000, "stock": 2})["ok"])
        tipo = next(t for t in self.api.listar_tipos() if t["nombre"] == "Audífonos bluetooth")
        self.assertTrue(self.api.guardar_tipo({**tipo, "icono": "auricular-inalambrico"})["ok"])
        self.assertTrue(self.api.guardar_preferencia("tema", "arena")["ok"])
        tok, _ = self.emparejar()
        st, r = self.pedir("/api/v1/productos?q=audifonos", tok)
        self.assertEqual(st, 200, r)
        p = r["productos"][0]
        self.assertEqual((p["tipo"], p["icono"], p["foto"]), ("Audífonos bluetooth", "auricular-inalambrico", None))
        self.assertEqual(self.pedir("/api/v1/yo", tok)[1]["tema"], "arena")
        self.assertEqual(self.pedir("/api/v1/pulso", tok)[1]["tema"], "arena")

    def test_emparejar_guarda_solo_el_hash_y_el_codigo_es_de_un_solo_uso(self):
        c = self.api.celular_codigo("Laura", "vendedora")
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 200)
        with app.conectar() as con:
            fila = dict(con.execute("SELECT * FROM dispositivos").fetchone())
        self.assertNotIn(r["token"], str(fila))
        self.assertEqual(fila["token_hash"], app.hash_token(r["token"]))
        self.assertEqual((fila["nombre"], fila["rol"]), ("Laura", "vendedora"))
        st, r2 = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 400, "el mismo código no sirve dos veces")
        self.assertTrue(self.api.celular_codigo_usado(c["codigo"])["usado"])
        self.assertFalse(self.api.celular_codigo("", "dueno")["ok"])
        self.assertFalse(self.api.celular_codigo("Ana", "jefe")["ok"])

    def test_el_codigo_vence_a_los_10_minutos(self):
        c = self.api.celular_codigo("Laura", "vendedora")
        self.api._codigos[c["codigo"]]["vence"] -= 601
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 400)
        self.assertIn("venció", r["error"])

    def test_limita_los_codigos_equivocados(self):
        for _ in range(5):
            self.assertEqual(self.pedir("/api/v1/emparejar", datos={"codigo": "000000"})[0], 400)
        c = self.api.celular_codigo("Laura", "vendedora")
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 429, "6.º intento en el mismo minuto: bloqueado aunque el código sea bueno")

    def test_la_vendedora_no_ve_ganancias_costos_deudas_ni_facturas(self):
        self.producto()
        dueno, _ = self.emparejar("Uriel", "dueno")
        vende, _ = self.emparejar("Laura", "vendedora")
        for ruta in ("/api/v1/mes", "/api/v1/facturas", "/api/v1/deudas"):
            self.assertEqual(self.pedir(ruta, vende)[0], 403, ruta)
            self.assertEqual(self.pedir(ruta, dueno)[0], 200, ruta)
        for ruta, datos in (("/api/v1/pagar-deuda", {"id": 1, "monto": 1, "periodo": "unica"}), ("/api/v1/pagar-factura", {"id": 1})):
            self.assertEqual(self.pedir(ruta, vende, {**datos, "uid": "u" * 12})[0], 403, ruta)
        st, h = self.pedir("/api/v1/hoy", vende)
        self.assertIsNone(h["ganancia"])
        self.assertIsNotNone(self.pedir("/api/v1/hoy", dueno)[1]["ganancia"])
        prods = self.pedir("/api/v1/productos?q=vidrio", vende)[1]["productos"]
        self.assertTrue(prods and all("costo" not in p for p in prods))
        self.assertIn("costo", self.pedir("/api/v1/productos?q=vidrio", dueno)[1]["productos"][0])
        res = self.pedir("/api/v1/resumen?periodo=mes", vende)[1]
        self.assertIsNone(res["ganancia"]); self.assertIsNone(res["compras"])
        self.assertEqual(self.pedir("/api/v1/yo", vende)[1]["pestanas"], ["hoy", "vender", "registrar", "avisos"])
        self.assertIn("deudas", self.pedir("/api/v1/yo", dueno)[1]["pestanas"])
        self.assertNotIn("proveedores", self.pedir("/api/v1/avisos", vende)[1])

    def test_vender_anota_quien_y_no_duplica_si_se_reenvia(self):
        pid = self.producto(stock=5)
        tok, did = self.emparejar("Laura", "vendedora")
        venta = {"items": [{"origen": "principal", "id": pid, "cantidad": 2}], "metodo": "Nequi", "uid": "venta-abc-123"}
        st, r1 = self.pedir("/api/v1/vender", tok, venta)
        self.assertTrue(r1["ok"], r1)
        st, r2 = self.pedir("/api/v1/vender", tok, venta)
        self.assertEqual(r2["id"], r1["id"])
        self.assertTrue(r2["repetida"])
        self.assertEqual(len(self.api.rapido_ventas()), 1, "la misma petición dos veces = una sola venta")
        self.assertEqual(self.prod(pid)["stock"], 3)
        self.assertEqual(self.pedir("/api/v1/vender", tok, {**venta, "uid": ""})[0], 400, "sin uid no se registra")
        with app.conectar_rapido() as rc:
            self.assertEqual(rc.execute("SELECT dispositivo_id FROM ventas").fetchone()[0], did)
        hoy = self.pedir("/api/v1/hoy", tok)[1]
        self.assertEqual(hoy["ultimas"][0]["quien"], "Laura (celular)")
        with app.conectar() as con:
            act = con.execute("SELECT quien, texto FROM actividad WHERE tipo='venta'").fetchone()
        self.assertEqual(act["quien"], "Laura (celular)")
        self.assertIn("Vendió", act["texto"])
        self.api.rapido_registrar_venta([{"origen": "principal", "id": pid, "cantidad": 1}], "Efectivo")
        self.assertEqual(self.api.ventas_para_movil()["ventas"][0]["quien"], "PC")
        self.assertEqual({x["nombre"] for x in self.api.resumen_contrato("dia")["por_persona"]}, {"Laura", "PC"})

    def test_dos_celulares_venden_el_ultimo_al_mismo_tiempo(self):
        import threading as th
        pid = self.producto(stock=1)
        a, _ = self.emparejar("Laura", "vendedora")
        b, _ = self.emparejar("Uriel", "dueno")
        res = {}
        def vender(nombre, tok):
            res[nombre] = self.pedir("/api/v1/vender", tok, {"items": [{"origen": "principal", "id": pid}], "metodo": "Efectivo", "uid": f"ultimo-{nombre}"})[1]
        hilos = [th.Thread(target=vender, args=x) for x in (("a", a), ("b", b))]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        oks = [r for r in res.values() if r["ok"]]
        malas = [r for r in res.values() if not r["ok"]]
        self.assertEqual((len(oks), len(malas)), (1, 1), res)
        self.assertIn("ya no queda", malas[0]["error"].lower())
        self.assertEqual(self.prod(pid)["stock"], 0, "nunca queda en negativo")

    def test_solo_queda_uno(self):
        pid = self.producto(stock=1)
        tok, _ = self.emparejar()
        r = self.pedir("/api/v1/vender", tok, {"items": [{"origen": "principal", "id": pid, "cantidad": 2}], "metodo": "Efectivo", "uid": "dos-de-uno-1"})[1]
        self.assertIn("Solo queda 1", r["error"])

    def test_desconectar_quita_el_acceso_al_instante(self):
        tok, did = self.emparejar()
        self.assertEqual(self.pedir("/api/v1/yo", tok)[0], 200)
        self.assertTrue(self.api.celular_desconectar(did)["ok"])
        st, r = self.pedir("/api/v1/yo", tok)
        self.assertEqual(st, 401)
        self.assertTrue(r["emparejar"])
        self.assertFalse(self.api.celulares()["celulares"][0]["activo"], "queda en la lista como desconectado (no se borra)")
        self.assertEqual(self.pedir("/api/v1/yo", "token-inventado")[0], 401)

    def test_el_qr_viejo_sigue_sirviendo_con_su_aviso(self):
        import urllib.request
        pid = self.producto()
        with urllib.request.urlopen(f"{self.base}/m?t={self.api.token}", timeout=5) as r:
            self.assertIn("Empareja este celular para seguir usándolo".encode(), r.read())
        with urllib.request.urlopen(f"{self.base}/m", timeout=5) as r:
            self.assertIn(b"Conecta este celular", r.read(), "sin el token viejo abre la app nueva")
        st, prods = self.pedir("/api/productos?q=vidrio", headers={"X-Token": self.api.token})
        self.assertEqual((st, prods[0]["id"]), (200, pid))
        self.assertEqual(self.pedir(f"/api/foto?id={pid}", crudo=JPEG, headers={"X-Token": self.api.token, "Content-Type": "image/jpeg"})[1]["ok"], True)
        self.assertEqual(self.pedir("/api/v1/hoy", self.api.token)[0], 401, "el token viejo no entra a lo nuevo")

    def test_fotos_desde_el_celular(self):
        pid = self.producto()
        tok, did = self.emparejar()
        st, r = self.pedir(f"/api/v1/foto?id={pid}", tok, crudo=JPEG, headers={"Content-Type": "image/jpeg", "X-Uid": "foto-uid-0001"})
        self.assertTrue(r["ok"], r)
        foto = self.prod(pid)["foto"]
        import urllib.request
        req = urllib.request.Request(f"{self.base}/fotos/{foto}", headers={"Authorization": "Bearer " + tok})
        self.assertEqual(urllib.request.urlopen(req, timeout=5).read(), JPEG)
        st, r = self.pedir(f"/api/v1/foto?id={pid}", tok, crudo=JPEG + b"0" * (2 * 1024 * 1024), headers={"Content-Type": "image/jpeg", "X-Uid": "foto-uid-0002"})
        self.assertEqual(st, 413, "más de 2 MB: se rechaza")

    def test_registrar_producto_desde_el_celular(self):
        tok, did = self.emparejar("Laura", "vendedora")
        st, r = self.pedir("/api/v1/producto", tok, {"tipo": "Estuche 360", "refs": ["A15"], "precio": "25000", "cantidad": "4", "costo": "9000", "uid": "prod-uid-001"})
        self.assertTrue(r["ok"], r)
        p = self.prod(r["id"])
        self.assertEqual((p["stock"], p["precio"], p["costo"]), (4, 25000, 0), "la vendedora no pone costos")
        with app.conectar() as con:
            self.assertEqual(con.execute("SELECT dispositivo_id FROM productos WHERE id=?", (r["id"],)).fetchone()[0], did)
        self.assertEqual(self.pedir("/api/v1/producto", tok, {"tipo": "Estuche 360", "refs": ["A15"], "uid": "prod-uid-001"})[1]["id"], r["id"])

    def test_el_dueno_paga_una_deuda_y_una_factura(self):
        dueno, did = self.emparejar("Uriel", "dueno")
        d = self.api.guardar_deuda({"nombre": "Luz", "categoria": "Servicios", "monto": 100000, "frecuencia": "unica",
                                    "vence": (app.dt.date.today() - app.dt.timedelta(days=2)).isoformat()})["id"]
        self.assertEqual(self.api.resumen_contrato("dia")["pendientes"]["deudas_vencidas"], 100000)
        st, r = self.pedir("/api/v1/pagar-deuda", dueno, {"id": d, "monto": 40000, "periodo": "unica", "metodo": "Nequi", "uid": "deuda-uid-1"})
        self.assertTrue(r["ok"] and r["abono"], r)
        self.assertEqual(self.api.resumen_contrato("dia")["pendientes"]["deudas_vencidas"], 60000)
        f = self.api.guardar_factura({"proveedor": "Mayorista", "descripcion": "20 vidrios", "total": 200000, "modalidad": "credito",
                                      "fecha": app.dt.date.today().isoformat(), "fecha_pago": app.dt.date.today().isoformat()})
        self.assertTrue(f["ok"], f)
        self.assertEqual(self.pedir("/api/v1/facturas", dueno)[1]["debe_total"], 200000)
        st, r = self.pedir("/api/v1/pagar-factura", dueno, {"id": f["id"], "metodo": "Efectivo", "uid": "fact-uid-1"})
        self.assertTrue(r["ok"], r)
        with app.conectar() as con:
            self.assertEqual(con.execute("SELECT dispositivo_id FROM pagos_factura").fetchone()[0], did)
            self.assertEqual(con.execute("SELECT dispositivo_id FROM deuda_pagos").fetchone()[0], did)

    def test_contrato_de_resumen(self):
        pid = self.producto(costo=3000, precio=15000)
        self.api.rapido_registrar_venta([{"origen": "principal", "id": pid, "cantidad": 2}], "Nequi")
        self.api.crear_gasto("Almuerzo", 10000)
        tok, _ = self.emparejar("Uriel", "dueno")
        neg = self.pedir("/api/v1/negocio", tok)[1]
        self.assertEqual(set(neg), {"id", "nombre", "tipo", "app", "version"})
        self.assertEqual((neg["tipo"], neg["app"], neg["version"]), ("tienda", "scmoviltec", app.VERSION))
        self.assertEqual(app.Api().negocio()["id"], neg["id"], "el id del negocio no cambia")
        r = self.pedir("/api/v1/resumen?periodo=dia", tok)[1]
        self.assertEqual(set(r), {"negocio_id", "periodo", "desde", "hasta", "moneda", "vendido", "ventas", "por_metodo", "gastos", "compras",
                                  "ganancia", "meta", "pendientes", "por_persona"})
        self.assertEqual((r["vendido"], r["ventas"], r["por_metodo"], r["gastos"], r["moneda"]), (30000, 1, {"Nequi": 30000}, 10000, "COP"))
        self.assertEqual(r["ganancia"], 24000)
        self.assertEqual(set(r["pendientes"]), {"deudas_vencidas", "por_vencer_7d", "facturas_por_pagar"})
        self.assertEqual(self.pedir("/api/v1/resumen?periodo=anio", tok)[0], 400)
        self.assertTrue(self.api.guardar_nombre_negocio("SC Móvil Tec Centro")["ok"])
        self.assertEqual(self.pedir("/api/v1/negocio", tok)[1]["nombre"], "SC Móvil Tec Centro")

    def test_cors_solo_para_las_direcciones_del_pc(self):
        import urllib.request
        propia = self.api.direcciones()["local"]
        req = urllib.request.Request(self.base + "/api/v1/yo", method="OPTIONS", headers={"Origin": propia})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.headers["Access-Control-Allow-Origin"], propia)
        req = urllib.request.Request(self.base + "/api/v1/yo", method="OPTIONS", headers={"Origin": "https://otro-sitio.com"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertIsNone(r.headers["Access-Control-Allow-Origin"])

    def test_proximo_pago_igual_que_en_la_pantalla(self):
        hoy = app.dt.date(2026, 12, 25)
        d = {"monto": 900000, "frecuencia": "mensual", "dia_pago": 31, "desde": "2026-11-01", "pagos": [{"periodo": "2026-11", "monto": 900000}]}
        self.assertEqual(app.proximo_pago_deuda(d, hoy), {"vence": app.dt.date(2026, 12, 31), "periodo": "2026-12", "falta": 900000})
        d["dia_pago"] = 30
        d["desde"] = "2027-02-01"; d["pagos"] = []
        self.assertEqual(app.proximo_pago_deuda(d, hoy)["vence"], app.dt.date(2027, 2, 28), "mes corto: el último día")


    # ---------- conexión que no se cae (lo aprendido en Moviltec)
    def test_la_conexion_se_reutiliza_aunque_un_error_no_lea_el_cuerpo(self):
        """Keep-alive: un 401 a una petición con cuerpo no debe dañar la petición siguiente en la misma conexión."""
        import http.client, json as _json
        con = http.client.HTTPConnection("127.0.0.1", self.api.puerto, timeout=5)
        con.request("POST", "/api/v1/vender", body=b'{"items": [], "uid": "abcdefgh12"}', headers={"Content-Type": "application/json"})
        r = con.getresponse(); r.read()
        self.assertEqual(r.status, 401)
        sock = con.sock
        self.assertIsNotNone(sock, "la conexión sigue abierta (HTTP/1.1)")
        con.request("GET", "/api/v1/hola")
        r = con.getresponse()
        self.assertEqual((r.status, _json.loads(r.read())["app"]), (200, "scmoviltec"))
        self.assertIs(con.sock, sock, "la misma conexión atendió las dos peticiones")
        con.request("GET", "/sw.js")
        r = con.getresponse(); js = r.read().decode()
        self.assertEqual(r.status, 200)
        self.assertIn(f"scmoviltec-celular-{app.VERSION}", js, "el service worker lleva la versión de la app")
        self.assertNotIn("__VERSION__", js)
        con.close()

    def test_volver_a_escanear_con_su_llave_no_lo_repite(self):
        tok, did = self.emparejar("Laura", "vendedora")
        c = self.api.celular_codigo("Laura Gómez", "dueno")
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"], "anterior": tok})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["reanudado"])
        self.assertEqual((r["token"], r["dispositivo"]["id"], r["dispositivo"]["rol"]), (tok, did, "dueno"), "mismo celular, nombre y rol nuevos")
        with app.conectar() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM dispositivos").fetchone()[0], 1)
        self.assertEqual(self.pedir("/api/v1/mes", tok)[0], 200, "ahora es dueño")
        self.assertTrue(self.api.celular_codigo_usado(c["codigo"])["usado"])

    def test_sin_su_llave_elige_que_ya_estaba_conectado(self):
        tok_laura, laura = self.emparejar("Laura", "vendedora")
        _, ana = self.emparejar("Ana", "vendedora")
        _, uriel = self.emparejar("Uriel", "dueno")
        c = self.api.celular_codigo("Laura", "vendedora")
        st, r = self.pedir("/api/v1/emparejar/elegir", datos={"codigo": c["codigo"]})
        self.assertEqual(st, 200, r)
        self.assertEqual(sorted(x["id"] for x in r["celulares"]), sorted([laura, ana]), "solo los del mismo rol (nunca el del dueño)")
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"], "dispositivo": uriel})
        self.assertEqual(st, 400, "con un código de vendedora no se puede volver dueño")
        c = self.api.celular_codigo("Laura", "vendedora")
        self.pedir("/api/v1/emparejar/elegir", datos={"codigo": c["codigo"]})   # mirar la lista no gasta el código
        st, r = self.pedir("/api/v1/emparejar", datos={"codigo": c["codigo"], "dispositivo": laura})
        self.assertEqual(st, 200, r)
        nueva = r["token"]
        self.assertEqual(r["dispositivo"]["id"], laura)
        self.assertNotEqual(nueva, tok_laura)
        with app.conectar() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM dispositivos").fetchone()[0], 3, "no quedó repetido")
            self.assertNotIn(nueva, str([dict(x) for x in con.execute("SELECT * FROM celular_llaves")]), "solo el hash")
        for t in (tok_laura, nueva):   # la llave de antes sigue sirviendo (otra dirección, otro navegador)
            self.assertEqual(self.pedir("/api/v1/yo", t)[1]["nombre"], "Laura")
        self.assertTrue(self.api.celular_desconectar(laura)["ok"])
        for t in (tok_laura, nueva):
            self.assertEqual(self.pedir("/api/v1/yo", t)[0], 401, "desconectar corta todas sus llaves")
        self.assertEqual(self.pedir("/api/v1/emparejar/elegir", datos={"codigo": "999999"})[0], 400)

    def test_el_puerto_no_cambia_si_se_libera_a_tiempo(self):
        import socket, threading, servidor
        ocupado = socket.socket(); ocupado.bind(("0.0.0.0", 18791)); ocupado.listen()
        threading.Timer(1.0, ocupado.close).start()
        self.assertEqual(servidor.iniciar(None, Path(self._tmp.name), Path(self._tmp.name), "t", 18791, esperar=6), 18791,
                         "esperó a que la app anterior soltara el puerto")
        ocupado2 = socket.socket(); ocupado2.bind(("0.0.0.0", 18795)); ocupado2.listen()
        try:
            self.assertEqual(servidor.iniciar(None, Path(self._tmp.name), Path(self._tmp.name), "t", 18795, esperar=0), 18796)
        finally:
            ocupado2.close()

    def test_una_sola_app_abierta(self):
        import threading, instancia
        nombre = f"Local\\SCMoviltec-prueba-{os.getpid()}"
        a, b = instancia.Candado(nombre), instancia.Candado(nombre)
        self.assertTrue(a.tomar())
        res = {}
        t = threading.Thread(target=lambda: res.update(b=b.tomar(espera=0.3))); t.start(); t.join()
        self.assertFalse(res["b"], "la segunda no arranca mientras la primera está abierta")
        a.soltar()
        t = threading.Thread(target=lambda: (res.update(b=b.tomar(espera=1)), b.soltar())); t.start(); t.join()
        self.assertTrue(res["b"], "cerrada la primera, la siguiente sí abre")
        self.assertTrue(instancia.ya_abierto(self.api.puerto))
        self.assertFalse(instancia.ya_abierto(18799, espera=0.5))


class TestEnergia(unittest.TestCase):
    def test_lee_que_hace_la_tapa_en_ingles_y_en_espanol(self):
        import energia
        en = """Power Setting GUID: 5ca83367-6e45-459f-a27b-476b1d01c936  (Lid close action)
      Possible Setting Index: 000
      Possible Setting Friendly Name: Do nothing
    Current AC Power Setting Index: 0x00000001
    Current DC Power Setting Index: 0x00000001"""
        es = """GUID de configuración de energía: 5ca83367-6e45-459f-a27b-476b1d01c936  (Acción de cerrar la tapa)
    Índice de configuración de corriente alterna actual: 0x00000000
    Índice de configuración de corriente continua actual: 0x00000002"""
        self.assertEqual(energia.leer_tapa(en), {"hay_tapa": True, "enchufado": "dormir", "bateria": "dormir"})
        self.assertEqual(energia.leer_tapa(es), {"hay_tapa": True, "enchufado": "nada", "bateria": "hibernar"})
        self.assertFalse(energia.leer_tapa("Power Scheme GUID: 381b  (Balanced)")["hay_tapa"], "PC de escritorio: sin tapa")

    def test_no_se_duerme_enchufado_y_si_con_bateria(self):
        import energia
        enchufado = {"v": True}
        with mock.patch.object(energia, "corriente", lambda: {"enchufado": enchufado["v"], "bateria": 80, "tiene_bateria": True}):
            d = energia.Despierto(revisar_cada=0.05).iniciar()
            try:
                for _ in range(40):
                    if d.activo:
                        break
                    time.sleep(0.05)
                self.assertTrue(d.activo, "enchufado: se le pide a Windows que no duerma")
                enchufado["v"] = False
                for _ in range(40):
                    if not d.activo:
                        break
                    time.sleep(0.05)
                self.assertFalse(d.activo, "con batería: se deja dormir")
            finally:
                d.detener()
        self.assertFalse(d.activo)

class TestTailscale(unittest.TestCase):
    def test_lee_el_estado_y_quien_esta_directo_en_la_tienda(self):
        import json as _json
        import tailscale
        est = tailscale.leer_estado(_json.dumps({
            "BackendState": "Running", "Self": {"DNSName": "pc-tienda.tail123.ts.net.", "TailscaleIPs": ["100.64.0.1", "fd7a::1"]},
            "CertDomains": ["pc-tienda.tail123.ts.net"],
            "Peer": {"a": {"TailscaleIPs": ["100.64.0.2"], "CurAddr": "192.168.1.40:41641"},
                     "b": {"TailscaleIPs": ["100.64.0.3"], "CurAddr": "181.50.10.2:41641"}, "c": {"TailscaleIPs": ["100.64.0.4"], "CurAddr": ""}}}))
        self.assertEqual((est["conectado"], est["nombre"], est["ips"], est["https_activo"]), (True, "pc-tienda.tail123.ts.net", ["100.64.0.1"], True))
        self.assertEqual(est["directos"], ["100.64.0.2"])
        self.assertTrue(tailscale.es_tailscale("100.100.1.1"))
        self.assertFalse(tailscale.es_tailscale("192.168.1.5"))
