"""Генерує docs/class-diagram.dot з фактичного коду (атрибути й публічні методи).

Запуск з кореня проєкту:
    python tools/gen_class_diagram.py
    dot -Tpng -Gdpi=110 docs/class-diagram.dot -o docs/class-diagram.png
"""
import ast, html, inspect, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import models, pricing, services, database, main

def init_attrs(cls):
    try: src = inspect.getsource(cls.__init__)
    except (TypeError, OSError): return []
    src = inspect.cleandoc("\n" + src) if src.startswith(" ") else src
    tree = ast.parse(inspect.cleandoc(src) if src[0]==' ' else src)
    out = []
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign): targets = node.targets
        elif isinstance(node, ast.AnnAssign): targets = [node.target]
        for t in targets:
            for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
                if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == 'self' and not e.attr.startswith('_'):
                    out.append(e.attr) if e.attr not in out else None
    return out

def fmt_sig(fn):
    sig = inspect.signature(fn)
    params = [p for n, p in sig.parameters.items() if n != 'self']
    ps = ", ".join(n.name for n in params)
    ret = sig.return_annotation
    ret = "" if ret in (inspect._empty, None, 'None') else f": {ret}"
    return f"{fn.__name__}({ps}){ret}"

def methods(cls, include=None):
    res = []
    for name, obj in cls.__dict__.items():
        if name.startswith('_') and name not in ('__str__',): continue
        if include and name not in include: continue
        if isinstance(obj, property): res.append(f"/{name}  «property»"); continue
        f = obj.__func__ if isinstance(obj, (staticmethod, classmethod)) else obj
        if inspect.isfunction(f): res.append(("+" if not isinstance(obj, staticmethod) else "+«static» ") + fmt_sig(f))
    return res

def node(name, title, attrs, meths, color="#dbe8ff", stereo=None):
    e = lambda s: html.escape(s)
    head = (f"<i>&lt;&lt;{e(stereo)}&gt;&gt;</i><br/>" if stereo else "") + f"<b>{e(title)}</b>"
    rows = f'<tr><td bgcolor="{color}">{head}</td></tr>'
    if attrs is not None:
        rows += '<tr><td align="left" balign="left">' + ("".join(f"{e(a)}<br align=\"left\"/>" for a in attrs) or " ") + '</td></tr>'
    if meths:
        rows += '<tr><td align="left" balign="left">' + "".join(f"{e(m)}<br align=\"left\"/>" for m in meths) + '</td></tr>'
    return f'    {name} [label=<<table border="0" cellborder="1" cellspacing="0" cellpadding="4">{rows}</table>>];\n'

M = models
attrs = {c: init_attrs(c) for c in (M.Client, M.Service, M.OrderItem, M.Order, services.DryCleaningService, database.Database, main.ConsoleApp)}
out = ['digraph ClassDiagram {',
 '  graph [fontname="Arial", fontsize=16, rankdir=TB, nodesep=0.45, ranksep=0.7, pad=0.4, compound=true, newrank=true,',
 '         label="UML Class Diagram (фактична реалізація після рефакторингу): Система управління послугами хімчистки, варіант 12\\n ", labelloc=t];',
 '  node [shape=plaintext, fontname="Arial", fontsize=10];',
 '  edge [fontname="Arial", fontsize=9, color="#333333"];']

out.append('  subgraph cluster_main { label="main.py / console.py — інтерфейс"; style="rounded,dashed"; fontname="Arial"; fontsize=12; color="#888888";')
out.append(node("ConsoleApp", "ConsoleApp", ["+app: DryCleaningService"], [m for m in methods(main.ConsoleApp) if not m.startswith("+_")][:0] + ["+run()", "+clients_menu(), price_list_menu(), orders_view_menu()", "+create_order(), edit_order(), change_status()", "+cancel_order(), issue_order(), list_overdue()", "+search_clients(), search_services(), advanced_search()"]))
out.append(node("Console", "console.py", None, ["+ask(prompt, convert, allow_empty)", "+ask_optional(prompt, convert, hint)", "+ask_int(prompt), ask_yes_no(prompt), ask_sort(...)", "+parse_number(raw), parse_choice(raw, count), parse_date(raw)", "+print_table(headers, rows), fmt_date(value)", "+action(handler)  «decorator»", "+run_menu(title, items, exit_label)"], "#f2f2f2", "module"))
out.append('  }')

out.append('  subgraph cluster_services { label="services.py — сценарії та SQL-запити"; style="rounded,dashed"; fontname="Arial"; fontsize=12; color="#888888";')
svc_methods = [m for m in methods(services.DryCleaningService) if not m.startswith("+«static»")]
out.append(node("DryCleaningService", "DryCleaningService", ["+db: Database"], svc_methods, "#e8e0f5"))
out.append(node("OrderFilter", "OrderFilter", [f"+{f}" for f in services.OrderFilter.__dataclass_fields__], ["+describe(): str"], "#e8e0f5", "dataclass"))
out.append(node("NotFoundError", "NotFoundError", None, None, "#f8d7da", "exception"))
out.append('  }')

out.append('  subgraph cluster_models { label="models.py — предметна область та бізнес-правила"; style="rounded,dashed"; fontname="Arial"; fontsize=12; color="#888888";')
TYPES = {"id": "int", "full_name": "str", "phone": "str", "registered_at": "date", "orders": "list[Order]",
         "number": "int", "client": "Client", "accepted_at": "date", "tariff": "Tariff",
         "discount_policy": "DiscountPolicy", "status": "OrderStatus", "items": "list[OrderItem]",
         "discount": "Decimal", "total_price": "Decimal", "ready_date": "date", "issued_at": "date | None",
         "item_type": "str", "material": "Material", "color": "str", "defects": "str",
         "services": "dict[Service, Decimal]", "price": "Decimal", "name": "str", "base_price": "Decimal",
         "duration_days": "int", "is_active": "bool"}
for c in (M.Client, M.Order, M.OrderItem, M.Service):
    a = [f"+{x}: {TYPES.get(x, '')}".rstrip(": ") for x in attrs[c]]
    if c is M.Order: a.insert([i for i, x in enumerate(a) if x.startswith("+discount_policy")][0] + 1, "/is_urgent: bool  {= tariff is URGENT}")
    out.append(node(c.__name__, c.__name__, a, [m for m in methods(c) if not m.startswith("/")]))
out.append(node("OrderStatus", "OrderStatus", [f"{s.name} ({s.label})" for s in M.OrderStatus], ["/is_active, /is_final", "+allowed_next()"], "#f2f2f2", "enumeration"))
out.append(node("Material", "Material", [f"{m.name} (×{m.coefficient})" for m in M.Material], None, "#f2f2f2", "enumeration"))
out.append(node("PaymentMethod", "PaymentMethod", [f"{m.name} ({m.label})" for m in M.PaymentMethod], None, "#f2f2f2", "enumeration"))
out.append(node("Errors", "ValidationError, BusinessRuleError, InvalidTransitionError", None, None, "#f8d7da", "exceptions"))
out.append('  }')

out.append('  subgraph cluster_pricing { label="pricing.py — патерн Strategy"; style="rounded,dashed"; fontname="Arial"; fontsize=12; color="#888888";')
out.append(node("Tariff", "Tariff", ["+code: str", "+label: str"], ["+apply_price(items_sum): Decimal  «abstract»", "+term_days(max_duration): int  «abstract»", "+note(): str"], "#fff2cc", "abstract"))
out.append(node("StandardTariff", "StandardTariff", None, None, "#fff2cc"))
out.append(node("UrgentTariff", "UrgentTariff", ["+markup = 1.5"], None, "#fff2cc"))
out.append(node("DiscountPolicy", "DiscountPolicy", ["+label: str"], ["+applies_to(client): bool  «abstract»", "+discount(amount): Decimal  «abstract»"], "#fff2cc", "abstract"))
out.append(node("NoDiscount", "NoDiscount", None, None, "#fff2cc"))
out.append(node("RegularClientDiscount", "RegularClientDiscount", ["+rate = 0.05", "+min_issued = 5"], None, "#fff2cc"))
out.append(node("PriceBreakdown", "PriceBreakdown", [f"+{f}" for f in pricing.PriceBreakdown.__dataclass_fields__], None, "#fff2cc", "dataclass"))
out.append('  }')

out.append('  subgraph cluster_db { label="database.py — SQLite"; style="rounded,dashed"; fontname="Arial"; fontsize=12; color="#888888";')
out.append(node("Database", "Database", [f"+{x}" for x in attrs[database.Database]], methods(database.Database), "#e2f0d9"))
out.append(node("DatabaseError", "DatabaseError", None, None, "#f8d7da", "exception"))
out.append('  }')

out += [
 '  ConsoleApp -> DryCleaningService [arrowhead=vee, label=" використовує"];',
 '  ConsoleApp -> Console [style=dashed, arrowhead=vee, label=" «uses»"];',
 '  ConsoleApp -> OrderFilter [style=dashed, arrowhead=vee, label=" «creates»"];',
 '  DryCleaningService -> Database [arrowhead=vee, label=" db"];',
 '  DryCleaningService -> Order [style=dashed, arrowhead=vee, label=" «створює / завантажує»"];',
 '  DryCleaningService -> OrderFilter [style=dashed, arrowhead=vee];',
 '  NotFoundError -> Errors [arrowhead=empty, label=" BusinessRuleError"];',
 '  Client -> Order [arrowhead=none, taillabel="1", headlabel="0..*", label=" оформляє"];',
 '  Order -> OrderItem [dir=both, arrowtail=diamond, arrowhead=none, taillabel="1", headlabel="1..20", label=" містить"];',
 '  OrderItem -> Service [arrowhead=vee, taillabel="0..*", headlabel="1..*", label=" вибрані послуги"];',
 '  Order -> OrderStatus [style=dashed, arrowhead=vee];',
 '  Order -> PaymentMethod [style=dashed, arrowhead=vee];',
 '  OrderItem -> Material [style=dashed, arrowhead=vee];',
 '  Order -> Tariff [arrowhead=vee, taillabel="", headlabel="1", label=" tariff"];',
 '  Order -> DiscountPolicy [arrowhead=vee, headlabel="1", label=" discount_policy"];',
 '  Order -> PriceBreakdown [style=dashed, arrowhead=vee, label=" «creates»"];',
 '  Client -> RegularClientDiscount [style=dashed, arrowhead=vee, label=" is_regular()"];',
 '  StandardTariff -> Tariff [arrowhead=empty];',
 '  UrgentTariff -> Tariff [arrowhead=empty];',
 '  NoDiscount -> DiscountPolicy [arrowhead=empty];',
 '  RegularClientDiscount -> DiscountPolicy [arrowhead=empty];',
 '}']
open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'class-diagram.dot'), 'w', encoding='utf-8').write("\n".join(out)+"\n")
print("ok")
