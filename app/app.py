"""Placeholder page that proves the Pi setup works. The real app replaces it."""

import os

from shiny import App, Inputs, Outputs, Session, reactive, render, ui

import db

VERSION = os.environ.get("APP_VERSION", "dev")
STARTS = db.record_start(VERSION)

app_ui = ui.page_fluid(
    ui.h1("Best Buds"),
    ui.p("The Pi setup is working. The plant queue will go here."),
    ui.tags.ul(
        ui.tags.li(f"Version: {VERSION[:7]}"),
        ui.tags.li(f"App starts recorded in the database: {STARTS}"),
        ui.tags.li("Live connection: ", ui.output_text("clicks", inline=True)),
    ),
    ui.input_action_button("ping", "Test the connection"),
    title="Best Buds",
)


def server(input: Inputs, output: Outputs, session: Session):
    @render.text
    @reactive.event(input.ping, ignore_none=False)
    def clicks():
        return f"OK, {input.ping()} clicks"


app = App(app_ui, server)
