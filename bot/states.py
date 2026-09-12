from aiogram.fsm.state import State, StatesGroup


class MedSetup(StatesGroup):
    waiting_for_name = State()
    waiting_for_time = State()
    waiting_for_confirmation = State()


class ExercisePlanSetup(StatesGroup):
    waiting_for_plan = State()


class GoalSetup(StatesGroup):
    waiting_for_weight = State()


class CheckinSetup(StatesGroup):
    waiting_for_time = State()


class ProfileSetup(StatesGroup):
    waiting_for_weight = State()
    waiting_for_height = State()
    waiting_for_age = State()
    waiting_for_goal = State()  # ответ приходит инлайн-кнопкой, состояние — маркер
