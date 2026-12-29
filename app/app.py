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
}
DONE = {**ACTIONS, "skip": "Skipped", "note": "Note"}
LOG_PAGE = 200  # Events shown at a time in the log.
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


def button(label: str, name: str, target: int | None = None, kind: str = "outline-secondary", about: str = "", **attrs):
    """A button inside a list. All of them report through the single `clicked` input."""
    return ui.tags.button(
        label,
        type="button",
        class_=f"btn btn-{kind}",
        aria_label=f"{label} {about}" if about else None,
        data_click=name,
        data_target_id=target,
        **attrs,
    )


def botanical_name(plant):
    genus, species, subspecies = plant["genus"], plant["species"], plant["subspecies"]
    parts = [genus and genus.capitalize(), species and species.lower(), subspecies]
    name = " ".join(part for part in parts if part)
    return ui.tags.span(ui.tags.em(name), class_="botanical") if name else None


def panel(title: str, *content):
    return ui.tags.section(ui.h2(title), *content, class_="panel")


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


app_ui = ui.page_fluid(
    ui.head_content(
        ui.tags.meta(name="viewport", content="width=device-width, initial-scale=1"),
        ui.tags.link(rel="icon", href=ICON),
        ui.include_css(Path(__file__).parent / "style.css"),
        ui.include_js(Path(__file__).parent / "app.js"),
        ui.include_js(Path(__file__).parent / "swipe.js"),
    ),
    ui.tags.header(
        ui.h1("Best Buds"),
        ui.tags.form(ui.tags.button("Log out", class_="btn btn-link"), method="post", action="/logout"),
    ),
    ui.navset_underline(
        ui.nav_panel("Today", ui.output_ui("today_view")),
        ui.nav_panel(
            "Plants",
            ui.div(
                ui.tags.input(
                    type="search",
                    id="plant_search",
                    class_="form-control",
                    placeholder="Search plants",
                    aria_label="Search plants",
                    autocomplete="off",
                ),
                button("Add a plant", "add", kind="primary"),
                class_="toolbar",
            ),
            ui.output_ui("plants_view"),
        ),
        ui.nav_panel(
            "Log",
            ui.div(
                ui.input_text("log_search", None, placeholder="Search the log", width="100%"),
                ui.input_select("log_type", None, {"": "All care", **DONE}, width="100%"),
                ui.input_select("log_location", None, {"": "All locations"}, width="100%"),
                class_="toolbar",
            ),
            ui.output_ui("log_view"),
        ),
        id="tab",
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
    last_swipe: reactive.value[tuple[list[int], int] | None] = reactive.value(None)  # Events, plant.
    log_limit = reactive.value(LOG_PAGE)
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
            [
                ui.tags.section(
                    ui.h3(place or "No location", class_="place"),
                    ui.tags.ul([queue_tile(status) for status in group], class_="tiles"),
                )
                for place, group in by_location(queue)
            ],
            ui.div(logged_today(), coming_up([s for s in active if s not in queue]), class_="panels"),
        )

    def by_location(statuses_in_order: list[PlantStatus]):
        """Consecutive plants in the same place, as (location, plants) pairs."""
        return [(place, list(group)) for place, group in groupby(statuses_in_order, key=lambda s: s.location)]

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
                ui.span("Skip", class_="hint hint-left", aria_hidden="true"),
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
                *care_buttons(status),
                class_="actions",
            ),
            ui.p("Swipe right to water, left to skip. ", following, class_="muted help"),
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
        event_ids, plant_id = last_swipe()
        marks = ",".join("?" * len(event_ids))
        done = conn.execute(f"SELECT action FROM active_events WHERE id IN ({marks}) ORDER BY id", event_ids)
        what = ", ".join(DONE[action] for (action,) in done)
        if not what:
            return None
        text = f"{plants()[plant_id]['nickname']} · {what}"
        return ui.tags.ul(ui.tags.li(ui.span(text), button("Undo", "undo_last", about=text)), class_="rows")

    def care_buttons(status: PlantStatus):
        """In the same order as the swipes: left to skip, right to water."""
        name = status.nickname
        return (
            button("Skip", "skip", status.plant_id, about=name),
            button("Other", "log", status.plant_id, about=name),
            button("Water", "water", status.plant_id, "primary", name),
        )

    def queue_tile(status: PlantStatus):
        return ui.tags.li(
            ui.div(
                ui.h4(status.nickname, " ", ui.span("Overdue", class_="overdue") if status.overdue else None),
                botanical_name(plants()[status.plant_id]),
                ui.div(last_watered(status)),
                projected(status, today()),
            ),
            ui.div(*care_buttons(status), class_="actions"),
        )

    def logged_today():
        rows = conn.execute(
            "SELECT id, plant_id, action, note FROM active_events WHERE occurred_on = ? ORDER BY id DESC",
            (today().isoformat(),),
        ).fetchall()
        if not rows:
            return None
        return panel(
            "Done today",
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
                class_="rows scroll",
            ),
        )

    def coming_up(waiting: list[PlantStatus]):
        later = sorted((s for s in waiting if s.check_on > today()), key=lambda s: (s.due_on, s.name_order))
        if not later:
            return None
        return panel(
            "Coming up",
            ui.tags.ul(
                [ui.tags.li(ui.tags.strong(s.nickname), projected(s, today()), class_="stacked") for s in later],
                class_="rows scroll",
            ),
        )

    @render.ui
    def plants_view():
        archived = [plant for plant in plants().values() if plant["archived_on"]]
        active = sorted(
            statuses(), key=lambda s: (s.location is None, (s.location or "").lower(), s.name_order)
        )
        history: dict[int, list] = {}
        for plant_id, *event in conn.execute(
            "SELECT plant_id, occurred_on, action, note FROM ("
            " SELECT *, row_number() OVER (PARTITION BY plant_id ORDER BY occurred_on DESC, id DESC) AS place"
            " FROM active_events) WHERE place <= 5 ORDER BY place"
        ):
            history.setdefault(plant_id, []).append(event)
        return ui.TagList(
            ui.p("No plants match.", class_="muted no-match", hidden=True),
            [location_table(place, group, history) for place, group in by_location(active)],
            ui.tags.details(
                ui.tags.summary("Archived", ui.span(str(len(archived)), class_="count")),
                ui.tags.ul(
                    [
                        ui.tags.li(
                            ui.tags.strong(plant["nickname"]),
                            button("Restore", "restore", plant["id"], about=plant["nickname"]),
                        )
                        for plant in archived
                    ],
                    class_="rows",
                ),
                class_="location",
                data_key="archived",
            )
            if archived
            else None,
        )

    def location_table(place: str | None, group: list[PlantStatus], history: dict[int, list]):
        due = sum(s.check_on <= today() and not s.skipped_today for s in group)
        return ui.tags.details(
            ui.tags.summary(
                place or "No location",
                ui.span(str(len(group)), class_="count"),
                ui.span(f"{due} to check", class_="muted") if due else None,
            ),
            ui.tags.table(
                ui.tags.thead(
                    ui.tags.tr(
                        ui.tags.th("Plant", scope="col"),
                        ui.tags.th("Botanical name", scope="col", class_="wide"),
                        ui.tags.th("Last watered", scope="col", class_="wide"),
                        ui.tags.th("Next", scope="col"),
                    )
                ),
                [plant_rows(status, history.get(status.plant_id, [])) for status in group],
                class_="plants",
            ),
            class_="location",
            data_key=f"place-{place or ''}",
        )

    def plant_rows(status: PlantStatus, events: list):
        plant = plants()[status.plant_id]
        name = status.nickname
        detail_id = f"plant-{status.plant_id}"
        searchable = (name, plant["genus"], plant["species"], plant["subspecies"], plant["location"], plant["notes"])
        facts = {
            "Light (DLI)": plant["light_dli"],
            "Fertilize every": days(plant["fertilize_every_days"]) if plant["fertilize_every_days"] else None,
            "Notes": plant["notes"],
        }
        return ui.tags.tbody(
            ui.tags.tr(
                ui.tags.td(
                    ui.tags.button(
                        name, type="button", class_="expand", aria_expanded="false", aria_controls=detail_id
                    ),
                    ui.div(botanical_name(plant), class_="narrow"),
                ),
                ui.tags.td(botanical_name(plant), class_="wide"),
                ui.tags.td(last_watered(status), class_="wide"),
                ui.tags.td(
                    "Overdue" if status.overdue else short_date(status.due_on) if status.last_watered else "Check",
                    class_="late" if status.overdue else None,
                ),
                class_="summary-row",
            ),
            ui.tags.tr(
                ui.tags.td(
                    ui.div(
                        ui.div(
                            ui.div(last_watered(status)),
                            projected(status, today()),
                            [ui.div(ui.span(f"{label}: ", class_="muted"), str(v)) for label, v in facts.items() if v is not None],
                            ui.div(
                                button("Log care", "log", status.plant_id, about=name),
                                button("Edit", "edit", status.plant_id, about=name),
                                class_="actions",
                            ),
                        ),
                        ui.div(
                            ui.div("Recent care", class_="muted"),
                            ui.tags.ul(
                                [
                                    ui.tags.li(
                                        f"{short_date(date.fromisoformat(day))} · {DONE[action]}",
                                        f" ({note})" if note else None,
                                    )
                                    for day, action, note in events
                                ]
                            ),
                        )
                        if events
                        else None,
                        class_="details",
                    ),
                    colspan="4",
                ),
                id=detail_id,
                hidden=True,
            ),
            data_key=detail_id,
            data_search=" ".join(part for part in searchable if part).lower(),
        )

    @reactive.effect
    def fill_locations():
        plants()
        with reactive.isolate():
            chosen = input.log_location()
        places = db.get_locations(conn)
        ui.update_select(
            "log_location",
            choices={"": "All locations", **{place: place for place in places}},
            selected=chosen if chosen in places else "",
        )

    @reactive.effect
    @reactive.event(input.log_search, input.log_type, input.log_location)
    def first_page():
        log_limit.set(LOG_PAGE)

    @render.ui
    def log_view():
        plants()
        rows, total = db.find_events(
            conn, input.log_search(), input.log_type(), input.log_location(), limit=log_limit()
        )
        if not rows:
            return ui.p("Nothing in the log matches.", class_="muted")
        return ui.TagList(
            ui.p(f"{total} event{'' if total == 1 else 's'}, newest first", class_="muted"),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Date", scope="col"),
                            ui.tags.th("Plant", scope="col"),
                            ui.tags.th("Care", scope="col"),
                            ui.tags.th("Location", scope="col", class_="wide"),
                            ui.tags.th("Note", scope="col", class_="wide"),
                            ui.tags.th(ui.span("Undo", class_="visually-hidden"), scope="col"),
                        )
                    ),
                    ui.tags.tbody([log_row(row) for row in rows]),
                ),
                class_="log",
                tabindex="0",
                role="region",
                aria_label="Care log",
            ),
            button(f"Show older ({total - len(rows)} more)", "more") if total > len(rows) else None,
        )

    def log_row(row):
        day = date.fromisoformat(row["occurred_on"])
        about = f"{DONE[row['action']]} {row['nickname']} {day:%b} {day.day}"
        return ui.tags.tr(
            ui.tags.td(f"{day:%b} {day.day}", ui.span(f", {day.year}", class_="wide-inline"), class_="date"),
            ui.tags.td(ui.tags.strong(row["nickname"]), ui.div(botanical_name(row), class_="wide")),
            ui.tags.td(DONE[row["action"]], ui.div(row["note"], class_="muted narrow") if row["note"] else None),
            ui.tags.td(row["location"], class_="wide"),
            ui.tags.td(row["note"], class_="wide"),
            ui.tags.td(button("Undo", "undo", row["id"], "link", about, data_confirm=f"Undo this? {about}")),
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
        elif name == "more":
            log_limit.set(log_limit() + LOG_PAGE)
        elif name in ("undo", "undo_last"):
            event_ids = [target] if name == "undo" else last_swipe()[0] if last_swipe() else []
            for event_id in event_ids:
                try:
                    db.undo_event(conn, event_id)
                except ValueError:
                    pass  # Already undone, for example on another device.
            if last_swipe() and set(event_ids) & set(last_swipe()[0]):
                set_aside.set(set_aside() - {last_swipe()[1]})
                if name == "undo_last":
                    last_swipe.set(None)
            refresh()
        elif target not in plants():
            return
        elif name in ("water", "skip"):
            # A double tap arrives after the plant has already left the queue.
            if any(s.plant_id == target for s in daily_queue(plant_statuses(conn, date.today()), date.today())):
                last_swipe.set(([db.log_event(conn, target, name)], target))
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
                ui.input_checkbox_group("log_actions", "What did you do? Pick all that apply.", ACTIONS),
                ui.input_date("log_date", "When?", value=date.today(), max=date.today()),
                ui.input_text_area("log_note", "Note", rows=2),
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
            ui.notification_show("Pick today or an earlier date.", type="error", duration=3)
            return
        # A note with nothing ticked is an event of its own.
        actions = input.log_actions() or (["note"] if note else [])
        if not actions:
            ui.notification_show("Tick what you did, or write a note.", type="error", duration=3)
            return
        logging.set(None)  # So a double tap saves once.
        moment = datetime.now() if when == date.today() else when
        event_ids = db.log_events(conn, plant_id, actions, moment, note or None)
        if cards() is not None:
            set_aside.set(set_aside() | {plant_id})
            last_swipe.set((event_ids, plant_id))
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
            ui.notification_show(error, type="error", duration=3)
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
            ui.notification_show(f"You already have a plant called {nickname}. Check the archive too.", type="error", duration=3)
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
