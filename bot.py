from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
import db
from common import kb, esc, show, Admin

CUR = ["USD", "USDT", "EUR", "RUB"]


class Rec(StatesGroup):
    amount = State()
    currency = State()
    note = State()
    order = State()


class Margin(StatesGroup):
    oid = State()


def build():
    r = Router()
    r.message.filter(Admin())
    r.callback_query.filter(Admin())

    async def menu(bot, uid):
        rows = [[("➕ Доход", "fk:in"), ("➖ Расход", "fk:out")], [("📊 Сводка", "fsum"), ("📦 Маржа по заказу", "fmar")]]
        await show(bot, uid, "finance_menu", "💰 <b>SCALEUP Finance</b>\nУчёт доходов и расходов. Бот ничего не переводит: выплаты делаете вы сами.", kb(rows, home=False))

    @r.message(CommandStart())
    async def start(m: Message, state: FSMContext):
        await state.clear()
        await menu(m.bot, m.from_user.id)

    @r.callback_query(F.data == "home")
    async def home(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.answer()
        await menu(cb.bot, cb.from_user.id)

    @r.callback_query(F.data.startswith("fk:"))
    async def kind(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.set_state(Rec.amount)
        await state.update_data(kind=cb.data[3:])
        await cb.message.answer("Сумма (число):")

    @r.message(Rec.amount, F.text)
    async def amount(m: Message, state: FSMContext):
        try:
            a = float(m.text.replace(",", ".").strip())
        except ValueError:
            return await m.answer("Нужно число")
        await state.update_data(amount=a)
        await state.set_state(Rec.currency)
        await m.answer("Валюта:", reply_markup=kb([[(c, f"fc:{c}") for c in CUR]], home=False))

    @r.callback_query(F.data.startswith("fc:"), Rec.currency)
    async def cur(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.update_data(currency=cb.data[3:])
        await state.set_state(Rec.note)
        await cb.message.answer("Описание (за что/от кого/кому):")

    @r.message(Rec.note, F.text)
    async def note(m: Message, state: FSMContext):
        await state.update_data(note=m.text[:300])
        await state.set_state(Rec.order)
        await m.answer("Номер заказа, к которому относится запись (число), или «-»:")

    @r.message(Rec.order, F.text)
    async def order(m: Message, state: FSMContext):
        t = m.text.strip()
        oid = None if t == "-" else int(t) if t.isdigit() else -1
        if oid == -1:
            return await m.answer("Число или «-»")
        d = await state.get_data()
        await state.clear()
        await db.run("INSERT INTO finance(kind,amount,currency,note,order_id,actor) VALUES(?,?,?,?,?,?)",
                     (d["kind"], d["amount"], d["currency"], d["note"], oid, m.from_user.id))
        await db.audit(m.from_user.id, f"finance {d['kind']} {d['amount']} {d['currency']}")
        await m.answer("✅ Запись добавлена.", reply_markup=kb([[("📊 Сводка", "fsum")]]))

    @r.callback_query(F.data == "fsum")
    async def summary(cb: CallbackQuery):
        await cb.answer()
        rows = await db.q("SELECT currency, kind, SUM(amount) s FROM finance GROUP BY currency, kind")
        agg = {}
        for x in rows:
            agg.setdefault(x["currency"], {})[x["kind"]] = x["s"]
        t = "\n".join(f"<b>{c}</b>: доход {d.get('in', 0):.2f} · расход {d.get('out', 0):.2f} · прибыль {d.get('in', 0) - d.get('out', 0):.2f}"
                      for c, d in agg.items()) or "Записей нет."
        last = await db.q("SELECT * FROM finance ORDER BY id DESC LIMIT 8")
        t += "\n\nПоследние записи:\n" + "\n".join(
            f"{'➕' if x['kind'] == 'in' else '➖'} {x['amount']} {x['currency']} — {esc(x['note'] or '')}" for x in last)
        await cb.message.answer("📊 <b>Сводка</b>\n" + t, reply_markup=kb([]))

    @r.callback_query(F.data == "fmar")
    async def margin(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.set_state(Margin.oid)
        await cb.message.answer("Номер заказа:")

    @r.message(Margin.oid, F.text)
    async def margin_show(m: Message, state: FSMContext):
        if not m.text.strip().isdigit():
            return await m.answer("Нужно число")
        oid = int(m.text.strip())
        await state.clear()
        rows = await db.q("SELECT currency, kind, SUM(amount) s FROM finance WHERE order_id=? GROUP BY currency, kind", (oid,))
        agg = {}
        for x in rows:
            agg.setdefault(x["currency"], {})[x["kind"]] = x["s"]
        t = "\n".join(f"{c}: доход {d.get('in', 0):.2f}, расход {d.get('out', 0):.2f}, маржа {d.get('in', 0) - d.get('out', 0):.2f}"
                      for c, d in agg.items()) or "По заказу нет записей."
        await m.answer(f"📦 <b>Заказ #{oid}</b>\n{t}", reply_markup=kb([]))

    return [r]
