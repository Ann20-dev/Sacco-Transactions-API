import logging
import secrets
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.metrics import (
    MEMBERS_CREATED,
    TRANSACTION_AMOUNT,
    TRANSACTIONS,
    MetricsMiddleware,
)
from app.models import Member, Transaction
from app.schemas import (
    AmountIn,
    BalanceOut,
    MemberCreate,
    MemberOut,
    TransactionOut,
)

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("sacco")

app = FastAPI(
    title="SACCO Transactions API",
    description="Simulated SACCO member savings API. Mock data only.",
    version="1.0.0",
)
app.add_middleware(MetricsMiddleware)


def _get_member(db: Session, member_id: int, lock: bool = False) -> Member:
    stmt = select(Member).where(Member.id == member_id)
    if lock:
        # Row lock so two concurrent withdrawals cannot both pass the balance check.
        stmt = stmt.with_for_update()
    member = db.scalars(stmt).first()
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return member


@app.get("/health", tags=["ops"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        log.exception("health check: database unreachable")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable") from exc
    return {"status": "ok"}


@app.get("/metrics", tags=["ops"])
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post(
    "/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
    tags=["members"],
)
def create_member(payload: MemberCreate, db: Session = Depends(get_db)):
    member = Member(
        member_number=f"SAC-{secrets.token_hex(4).upper()}",
        full_name=payload.full_name,
        phone=payload.phone,
        balance=Decimal("0.00"),
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    MEMBERS_CREATED.inc()
    log.info("member created id=%s number=%s", member.id, member.member_number)
    return member


@app.get("/members/{member_id}", response_model=MemberOut, tags=["members"])
def get_member(member_id: int, db: Session = Depends(get_db)):
    return _get_member(db, member_id)


@app.post(
    "/members/{member_id}/deposit",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
    tags=["transactions"],
)
def deposit(member_id: int, payload: AmountIn, db: Session = Depends(get_db)):
    member = _get_member(db, member_id, lock=True)
    member.balance += payload.amount
    tx = Transaction(
        member_id=member.id,
        type="DEPOSIT",
        amount=payload.amount,
        balance_after=member.balance,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    TRANSACTIONS.labels("deposit", "success").inc()
    TRANSACTION_AMOUNT.labels("deposit").inc(float(payload.amount))
    log.info("deposit member=%s amount=%s", member.id, payload.amount)
    return tx


@app.post(
    "/members/{member_id}/withdraw",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
    tags=["transactions"],
)
def withdraw(member_id: int, payload: AmountIn, db: Session = Depends(get_db)):
    member = _get_member(db, member_id, lock=True)
    if member.balance < payload.amount:
        db.rollback()
        TRANSACTIONS.labels("withdrawal", "insufficient_funds").inc()
        log.warning("withdrawal rejected member=%s amount=%s", member.id, payload.amount)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Insufficient funds")
    member.balance -= payload.amount
    tx = Transaction(
        member_id=member.id,
        type="WITHDRAWAL",
        amount=payload.amount,
        balance_after=member.balance,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    TRANSACTIONS.labels("withdrawal", "success").inc()
    TRANSACTION_AMOUNT.labels("withdrawal").inc(float(payload.amount))
    log.info("withdrawal member=%s amount=%s", member.id, payload.amount)
    return tx


@app.get("/members/{member_id}/balance", response_model=BalanceOut, tags=["transactions"])
def balance(member_id: int, db: Session = Depends(get_db)):
    member = _get_member(db, member_id)
    return BalanceOut(
        member_id=member.id,
        member_number=member.member_number,
        balance=member.balance,
    )


@app.get(
    "/members/{member_id}/transactions",
    response_model=list[TransactionOut],
    tags=["transactions"],
)
def list_transactions(member_id: int, db: Session = Depends(get_db)):
    _get_member(db, member_id)
    stmt = (
        select(Transaction)
        .where(Transaction.member_id == member_id)
        .order_by(Transaction.id.desc())
    )
    return db.scalars(stmt).all()
