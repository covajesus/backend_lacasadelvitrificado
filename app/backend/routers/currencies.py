from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.backend.auth.auth_user import get_current_active_user
from app.backend.classes.currency_class import CurrencyClass
from app.backend.db.database import get_db
from app.backend.schemas import UserLogin

currencies = APIRouter(
    prefix="/currencies",
    tags=["Currencies"],
)


@currencies.get("/list")
def index(session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    data = CurrencyClass(db).get_list()
    return {"message": data}
