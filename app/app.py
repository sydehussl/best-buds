"""Best Buds: the daily watering queue and the plant list."""

import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from itertools import groupby
from pathlib import Path

from shiny import App, Inputs, Outputs, Session, reactive, render, req, ui

import db
from auth import RequireLogin
from schedule import PlantStatus, daily_queue, plant_statuses

VERSION = os.environ.get("APP_VERSION", "dev")
ACTIONS = {
    "water": "Watered",
    "repot": "Repotted",
    "fertilize": "Fertilized",
    "pest": "Treated for pests",
    "note": "Just a note",
}
DONE = {**ACTIONS, "skip": "Skipped", "note": "Note"}
ICON = (
    "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
    "<text y='.9em' font-size='90'>🌱</text></svg>"
)

with closing(db.connect()) as _conn:
    db.migrate(_conn)

# Goes up with every change, so other open browsers know to refresh.
_revision = 0


def days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def long_date(day: date) -> str:
    return f"{day:%A, %B} {day.day}"


def short_date(day: date) -> str:
    return f"{day:%a, %b} {day.day}"


def button(label: str, name: str, target: int | None = None, kind: str = "outline-secondary", about: str = ""):
    """A button inside a list. All of them report through the single `clicked` input."""
    return ui.tags.button(
        label,
        type="button",
        class_=f"btn btn-{kind}",
        aria_label=f"{label} {about}" if about else None,
        data_click=name,
        data_target_id=target,
    )


def botanical_name(plant: dict):
    genus, species, subspecies = plant["genus"], plant["species"], plant["subspecies"]
    parts = [genus and genus.capitalize(), species and species.lower(), subspecies]
    name = " ".join(part for part in parts if part)
    return ui.tags.div(ui.tags.em(name), class_="botanical") if name else None


def last_watered(status: PlantStatus) -> str:
    if status.days_since is None:
        return "No watering recorded yet"
    if status.days_since == 0:
        return "Watered today"
    return f"Watered {days(status.days_since)} ago"


def projected(status: PlantStatus, today: date):
    """The projected watering date, with the plausible window around it."""
    if status.last_watered is None:
        return None
    verb = "Was due" if status.due_on < today else "Water"
    when = "today" if status.due_on == today else f"around {short_date(status.due_on)}"
    window = f"{status.check_on:%b} {status.check_on.day} to {status.latest_on:%b} {status.latest_on.day}"
    return ui.div(ui.tags.strong(f"{verb} {when}"), ui.span(f" ({window})", class_="muted"), class_="projected")


app_ui = ui.page_fixed(
    ui.head_content(
        ui.tags.meta(name="viewport", content="width=device-width, initial-scale=1"),
        ui.tags.link(rel="icon", href=ICON),
        ui.include_css(Path(__file__).parent / "style.css"),
        ui.include_js(Path(__file__).parent / "swipe.js"),
        ui.tags.script(
            """
            document.addEventListener("click", (event) => {
              const button = event.target.closest("[data-click]");
              if (!button) return;
              Shiny.setInputValue("clicked", {
                name: button.dataset.click,
                target: button.dataset.targetId ? Number(button.dataset.targetId) : null,
              }, { priority: "event" });
            });
            """
        ),
    ),
    ui.tags.header(
        ui.h1("Best Buds"),
        ui.tags.form(ui.tags.button("Log out", class_="btn btn-link"), method="post", action="/logout"),
    ),
    ui.navset_underline(
        ui.nav_panel("Today", ui.output_ui("today_view")),
        ui.nav_panel("Plants", ui.output_ui("plants_view")),
    ),
    ui.tags.footer(f"Version {VERSION[:7]}"),
    title="Best Buds",
    lang="en",
)


def server(input: Inputs, output: Outputs, session: Session):
    conn = db.connect()
    session.on_ended(conn.close)

    changed = reactive.value(0)
    editing: reactive.value[int | None] = reactive.value(None)
    logging: reactive.value[int | None] = reactive.value(None)

    # The round of cards opened by "Start watering": plant ids in order, or None when closed.
    cards: reactive.value[list[int] | None] = reactive.value(None)
    set_aside: reactive.value[frozenset[int]] = reactive.value(frozenset())  # Handled with Other.
    last_swipe: reactive.value[tuple[int, int, str] | None] = reactive.value(None)  # Event, plant, action.
    own_changes = 0

    # Catches midnight passing and changes made on another device. This device's own
    # changes are left out, because redrawing for them late would interrupt a swipe.
    @reactive.poll(lambda: (date.today(), _revision - own_changes), 5)
    def clock():
        return date.today()

    def refresh():
        global _revision
        nonlocal own_changes
        _revision += 1
        own_changes += 1
        changed.set(changed() + 1)

    @reactive.calc
    def today() -> date:
        clock()
        changed()
        return date.today()

    @reactive.calc
    def plants() -> dict[int, dict]:
        today()
        changed()
        clock()
        return {plant["id"]: plant for plant in db.get_plants(conn)}

    @reactive.calc
    def statuses() -> list[PlantStatus]:
        plants()
        return plant_statuses(conn, today())

    @render.ui
    def today_view():
        active = statuses()
        queue = daily_queue(active, today())
        if cards() is not None:
            return card_view(queue)
        if not active:
            return ui.div(
                ui.h2("Add your first plant"),
                ui.p("Give it a name and how often you usually water it. It will show up here when it's time to check it."),
                button("Add a plant", "add", kind="primary"),
                class_="empty",
            )
        count = f"{len(queue)} plant{'' if len(queue) == 1 else 's'} to check" if queue else "Nothing to check today"
        return ui.TagList(
            ui.div(
                ui.div(ui.h2(count), ui.div(long_date(today()), class_="muted")),
                button("Start watering", "start", kind="primary") if queue else None,
                class_="heading",
            ),
            by_location(queue, queue_row),
            logged_today(),
            coming_up([s for s in active if s not in queue]),
        )

    def by_location(statuses_in_order: list[PlantStatus], row):
        groups = [(place, list(group)) for place, group in groupby(statuses_in_order, key=lambda s: s.location)]
        if [place for place, _ in groups] == [None]:
            return ui.tags.ul([row(status) for status in statuses_in_order], class_="rows")
        return ui.TagList(
            [
                ui.tags.section(
                    ui.h3(place or "No location", class_="place"),
                    ui.tags.ul([row(status) for status in group], class_="rows"),
                )
                for place, group in groups
            ]
        )

    def card_view(queue: list[PlantStatus]):
        due = {status.plant_id: status for status in queue}
        left = [due[id] for id in cards() if id in due and id not in set_aside()]
        total = len(cards())
        top = ui.div(
            ui.span(f"{total - len(left) + 1} of {total}" if left else "", class_="muted"),
            button("Stop", "stop") if left else None,
            class_="heading",
        )
        return ui.div(top, card(left) if left else all_done(), last_done(), class_="deck")

    def card(left: list[PlantStatus]):
        status = left[0]
        name = status.nickname
        plant = plants()[status.plant_id]
        here = sum(s.location == status.location for s in left)
        following = f"Next: {left[1].nickname}" if len(left) > 1 else "Last one"
        return ui.TagList(
            ui.div(
                ui.span("Water", class_="hint hint-right", aria_hidden="true"),
                ui.span("Other", class_="hint hint-left", aria_hidden="true"),
                ui.div(f"{status.location or 'No location'} · {here} left here", class_="place"),
                ui.h2(name, " ", ui.span("Overdue", class_="overdue") if status.overdue else None),
                botanical_name(plant),
                ui.div(last_watered(status)),
                projected(status, today()),
                ui.p(plant["notes"], class_="muted") if plant["notes"] else None,
                class_="swipe",
                data_plant_id=status.plant_id,
            ),
            ui.div(
                button("Other", "log", status.plant_id, about=name),
                button("Skip", "skip", status.plant_id, about=name),
                button("Water", "water", status.plant_id, "primary", name),
                class_="actions",
            ),
            ui.p("Swipe right to water, left for other. ", following, class_="muted help"),
        )

    def all_done():
        return ui.div(
            ui.h2("All done"),
            ui.p("You've been through every plant in today's queue."),
            button("Back to today", "stop", kind="primary"),
            class_="empty",
        )

    def last_done():
        if last_swipe() is None:
            return None
        event_id, plant_id, action = last_swipe()
        text = f"{plants()[plant_id]['nickname']} · {DONE[action]}"
        return ui.tags.ul(
            ui.tags.li(ui.span(text), button("Undo", "undo", event_id, about=text)), class_="rows compact"
        )

    def queue_row(status: PlantStatus):
        badge = ui.span("Overdue", class_="overdue") if status.overdue else None
        name = status.nickname
        return ui.tags.li(
            ui.div(
                ui.h3(name, " ", badge),
                botanical_name(plants()[status.plant_id]),
                ui.div(last_watered(status)),
                projected(status, today()),
            ),
            ui.div(
                button("Water", "water", status.plant_id, "primary", name),
                button("Skip", "skip", status.plant_id, about=name),
                button("Other", "log", status.plant_id, about=name),
                class_="actions",
            ),
        )

    def logged_today():
        rows = conn.execute(
            "SELECT id, plant_id, action, note FROM active_events WHERE occurred_on = ? ORDER BY id DESC",
            (today().isoformat(),),
        ).fetchall()
        if not rows:
            return None
        return ui.tags.section(
            ui.h2("Done today"),
            ui.tags.ul(
                [
                    ui.tags.li(
                        ui.div(
                            ui.tags.strong(plants()[plant_id]["nickname"]),
                            f" · {DONE[action]}",
                            ui.div(note, class_="muted") if note else None,
                        ),
                        button("Undo", "undo", event_id, about=f"{DONE[action]} {plants()[plant_id]['nickname']}"),
                    )
                    for event_id, plant_id, action, note in rows
                ],
                class_="rows compact",
            ),
        )

    def coming_up(waiting: list[PlantStatus]):
        later = sorted((s for s in waiting if s.check_on > today()), key=lambda s: (s.due_on, s.nickname.lower()))
        if not later:
            return None
        return ui.tags.section(
            ui.h2("Coming up"),
            ui.tags.ul(
                [
                    ui.tags.li(ui.tags.strong(s.nickname), projected(s, today()))
                    for s in later[:5]
                ],
                class_="rows compact upcoming",
            ),
        )

    @render.ui
    def plants_view():
        archived = [plant for plant in plants().values() if plant["archived_on"]]
        active = sorted(
            statuses(), key=lambda s: (s.location is None, (s.location or "").lower(), s.nickname.lower())
        )
        return ui.TagList(
            ui.div(
                ui.h2(f"{len(active)} plant{'' if len(active) == 1 else 's'}"),
                button("Add a plant", "add", kind="primary"),
                class_="heading",
            ),
            by_location(active, plant_row),
            ui.tags.section(
                ui.h2("Archived"),
                ui.tags.ul(
                    [
                        ui.tags.li(
                            ui.tags.strong(plant["nickname"]),
                            button("Restore", "restore", plant["id"], about=plant["nickname"]),
                        )
                        for plant in archived
                    ],
                    class_="rows compact",
                ),
            )
            if archived
            else None,
        )

    def plant_row(status: PlantStatus):
        name = status.nickname
        return ui.tags.li(
            ui.div(
                ui.h3(name),
                botanical_name(plants()[status.plant_id]),
                ui.div(last_watered(status)),
                projected(status, today()),
            ),
            ui.div(
                button("Log care", "log", status.plant_id, about=name),
                button("Edit", "edit", status.plant_id, about=name),
                class_="actions",
            ),
        )

    @reactive.effect
    @reactive.event(input.clicked)
    def handle_click():
        name, target = input.clicked()["name"], input.clicked()["target"]
        if name == "add":
            show_plant_form(None)
        elif name == "start":
            queue = daily_queue(plant_statuses(conn, date.today()), date.today())
            cards.set([status.plant_id for status in queue])
            set_aside.set(frozenset())
            last_swipe.set(None)
        elif name == "stop":
            cards.set(None)
        elif name == "undo":
            try:
                db.undo_event(conn, target)
            except ValueError:
                pass  # Already undone, for example on another device.
            if last_swipe() and last_swipe()[0] == target:
                set_aside.set(set_aside() - {last_swipe()[1]})
                last_swipe.set(None)
            refresh()
        elif target not in plants():
            return
        elif name in ("water", "skip"):
            # A double tap arrives after the plant has already left the queue.
            if any(s.plant_id == target for s in daily_queue(plant_statuses(conn, date.today()), date.today())):
                last_swipe.set((db.log_event(conn, target, name), target, name))
            refresh()
        elif name == "log":
            show_log_form(target)
        elif name == "edit":
            show_plant_form(target)
        elif name == "restore":
            db.set_archived(conn, target, False)
            refresh()

    def show_log_form(plant_id: int):
        logging.set(plant_id)
        ui.modal_show(
            ui.modal(
                ui.input_radio_buttons("log_action", "What did you do?", ACTIONS, selected="repot"),
                ui.input_date("log_date", "When?", value=date.today(), max=date.today()),
                ui.input_text_area("log_note", "Note (optional)", rows=2),
                title=plants()[plant_id]["nickname"],
                footer=(ui.modal_button("Cancel"), ui.input_action_button("log_save", "Save", class_="btn-primary")),
                easy_close=True,
                fade=False,
            )
        )

    @reactive.effect
    @reactive.event(input.log_save)
    def save_log():
        plant_id = req(logging())
        when, note = input.log_date(), input.log_note().strip()
        if when is None or when > date.today():
            ui.notification_show("Pick today or an earlier date.", type="error")
            return
        if input.log_action() == "note" and not note:
            ui.notification_show("Write something in the note first.", type="error")
            return
        logging.set(None)  # So a double tap saves once.
        moment = datetime.now() if when == date.today() else when
        event_id = db.log_event(conn, plant_id, input.log_action(), moment, note or None)
        if cards() is not None:
            set_aside.set(set_aside() | {plant_id})
            last_swipe.set((event_id, plant_id, input.log_action()))
        ui.modal_remove()
        refresh()

    def show_plant_form(plant_id: int | None):
        editing.set(plant_id)
        plant = plants().get(plant_id, {})

        def value(column):
            return plant.get(column) or ""

        def number(column):
            return plant.get(column)

        ui.modal_show(
            ui.modal(
                ui.input_text("plant_nickname", "Name", value("nickname"), width="100%"),
                ui.input_numeric(
                    "plant_water", "Water about every (days)", number("water_every_days") or 7, min=1, step=1, width="100%"
                ),
                ui.p("Used until there are 3 gaps between waterings to learn from.", class_="muted help"),
                ui.input_selectize(
                    "plant_location",
                    "Location (pick one, or type a new one)",
                    ["", *db.get_locations(conn)],
                    selected=value("location"),
                    options={"create": True, "placeholder": "Kitchen, bedroom..."},
                    width="100%",
                ),
                ui.layout_columns(
                    ui.input_text("plant_genus", "Genus", value("genus")),
                    ui.input_text("plant_species", "Species", value("species")),
                    ui.input_text("plant_subspecies", "Subspecies or cultivar", value("subspecies")),
                    ui.input_numeric(
                        "plant_fertilize", "Fertilize every (days)", number("fertilize_every_days"), min=1, step=1
                    ),
                    ui.input_numeric("plant_light", "Light (DLI)", number("light_dli"), min=0, step=0.5),
                    col_widths={"sm": 6},
                ),
                ui.input_text_area("plant_notes", "Notes", value("notes"), rows=2, width="100%"),
                title=f"Edit {plant['nickname']}" if plant else "Add a plant",
                footer=(
                    ui.input_action_button("plant_archive", "Archive", class_="btn-link archive") if plant else None,
                    ui.modal_button("Cancel"),
                    ui.input_action_button("plant_save", "Save", class_="btn-primary"),
                ),
                fade=False,
            )
        )

    @reactive.effect
    @reactive.event(input.plant_save)
    def save_plant():
        def whole(value):
            return value is None or (value >= 1 and value == int(value))

        nickname, water = input.plant_nickname().strip(), input.plant_water()
        fertilize, light = input.plant_fertilize(), input.plant_light()
        error = None
        if not nickname:
            error = "Give the plant a name."
        elif water is None or not whole(water):
            error = "Watering days must be a whole number, 1 or more."
        elif not whole(fertilize):
            error = "Fertilizing days must be a whole number, 1 or more."
        elif light is not None and light < 0:
            error = "Light can't be negative."
        if error:
            ui.notification_show(error, type="error")
            return

        details = {
            "genus": input.plant_genus().strip() or None,
            "species": input.plant_species().strip() or None,
            "subspecies": input.plant_subspecies().strip() or None,
            "fertilize_every_days": int(fertilize) if fertilize else None,
            "light_dli": light,
            "location": db.match_location(conn, input.plant_location() or ""),
            "notes": input.plant_notes().strip() or None,
        }
        try:
            if editing() is None:
                db.add_plant(conn, nickname, int(water), **details)
            else:
                db.update_plant(conn, editing(), nickname, int(water), **details)
        except sqlite3.IntegrityError:
            ui.notification_show(f"You already have a plant called {nickname}. Check the archive too.", type="error")
            return
        ui.modal_remove()
        refresh()

    @reactive.effect
    @reactive.event(input.plant_archive)
    def archive_plant():
        db.set_archived(conn, req(editing()), True)
        ui.modal_remove()
        refresh()


app = RequireLogin(App(app_ui, server))
