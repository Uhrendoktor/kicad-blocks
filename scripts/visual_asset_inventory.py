"""Single inventory for the visual capture fixture and the preview publisher."""

THEMED_VIEWS = (
    "native-browser",
    "library-browser",
    "library-browser-details",
    "library-browser-schematic",
    "library-folders",
    "task-hub",
    "task-hub-edit-maintain",
    "task-hub-checks-pcb",
    "instance-configuration",
    "implementation-variants",
    "implementation-details",
    "pcb-layout-manager",
    "add-pcb-layout-blank",
    "add-pcb-layout-file",
    "facade-editor",
)

ASSET_NAMES = frozenset(
    {
        *(f"{view}-{theme}.png" for view in THEMED_VIEWS for theme in ("light", "dark")),
        *(f"native-browser-{theme}-{page}.png" for theme in ("light", "dark") for page in (
            "narrow", "source", "details", "picker", "implementations", "parameters", "profiles", "layouts", "libraries",
        )),
        "block-picker-initial.png",
        "block-picker-filtered.png",
        "block-picker-profile.png",
        "block-picker-workflow.gif",
        "functional-block-facade.svg",
        "functional-block-implementation.svg",
        "functional-block-implementation.kicad_sch",
    }
)
