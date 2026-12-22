# Visual Language for the Editor

Status: proposal, 2026-12-22. Nothing of it is implemented.

This document proposes how the editor looks and how its parts behave.

**Relation to the redesign.** It builds on the [redesign by Michael Geramb and Andreas](https://github.com/mgeramb/xknx-editor/tree/claude/gui-redesign-test-impl-19731f). That redesign defines the layout (top bar, rail, navigator, workspace, inspector, drawer) and already has a design system with colors, type, sizes and 20 components. Many rules below come from there, for example one main action per zone, states that lead to their cause, and never color alone. Its layout, keyboard concept and text rules stay as they are.

This proposal adds three things: the reasoning behind the look, a set of values, checked for contrast, as an alternative to the current ones, and drafts for areas the redesign lists as not designed yet (Check, Catalog). Where the two differ, the maintainers decide. The differences are:

| | Redesign | This proposal |
| --- | --- | --- |
| Zones | All zones white, separated by lines | Frame slightly gray, content white |
| Accent | `#1f5fd1`, dark `#6aa3ff` | `#0a5fd0`, dark `#7ab2ff` |
| Primary button, dark | Light fill, dark text | `#1a66d2`, white text |
| Failed device | Cross | Diamond, plus the word |
| Changed value | 3 px bar | Pen |
| Sending address | Described in different ways | Outline and arrow |
| Control height | 30 px, touch 40 px | 28 px, touch 44 px |
| Group headings in the navigator | Capitals | As the user typed them |
| Density | Mouse and touch | Compact, normal and touch |

The reasoning comes first, because the values only make sense with it.

| Light, normal rows | Dark, compact rows |
| --- | --- |
| ![Project, light](visual-language/project-light.jpg) | ![Project, dark](visual-language/project-dark-compact.jpg) |

## Why Change the Look at All

Findings in today's UI, from the screenshots in `docs/images` and the code:

- **The main action is not recognizable.** "Program Device", "Test Programming" and "Reset…" have the same fill. The strongest color on the screen is the row of blue tabs.
- **State is hard to see.** The connection is small gray text at the bottom edge. In the light theme that gray reaches 3.7 : 1 and misses the 4.5 : 1 of WCAG AA.
- **The deciding column is cut off.** In `cockpit.png` the status column is cut off after one or two letters, while "Loaded" repeats the same word in 23 of 25 rows.
- **Gray has five meanings.** Labels, hints, placeholders, empty states and disabled controls share one color.
- **Light and dark look like two products.** The light theme has square corners and Windows colors, the dark one rounded corners and blue tabs.
- **Colors are scattered.** About 15 modules outside `theme.py` set their own.

## The Reasoning

### Good Application Design, Following Apple

Apple's [Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/) are the main reference, for their attitude and not for their controls. About half of the rules we looked at apply to Apple platforms only, and the editor also runs on Windows, Linux and in the browser.

| Principle | What we took from it |
| --- | --- |
| Simplicity is not minimalism | Programming, linking and connecting stay visible. Only rare actions go into the "…" menu. |
| Navigation and content are two layers | The frame is slightly gray and quiet, the content is opaque and flat. |
| A color has one meaning | Blue is action, selection, focus and a running operation. Green and orange are states. Red is failure and destructive actions. |
| Never color alone | Every state also has a shape or a word. |
| Prevent errors | Choices before typing, checks right at the field, undo before confirmation. |

We did not take over the glass effect. It needs the finished picture behind a window, which neither the desktop backends nor the browser protocol of the editor provide.

### Why People Accept Software (TAM and UTAUT)

The Technology Acceptance Model ([Davis 1989](https://doi.org/10.2307/249008)) and UTAUT ([Venkatesh et al. 2003](https://doi.org/10.2307/30036540), [2012](https://doi.org/10.2307/41410412)) describe what makes people want to use software. They explain the intention much better than the real use. The right column is our conclusion, not a result of the studies.

| What the research found | What we concluded |
| --- | --- |
| Habit, fit with the own way of working and usefulness relate most strongly to the intention to use software. Ease of use follows behind ([Blut et al. 2022](https://doi.org/10.17705/1jais.00719)). | Terms, object model and order of work stay as they are. |
| Over time, ease of use works more and more through usefulness ([TAM3, Venkatesh and Bala 2008](https://doi.org/10.1111/j.1540-5915.2008.00192.x)). | Short paths, keyboard and fast scanning matter for professionals too. |
| The sense of being in control stays important (TAM3). | Undo, visible progress and a clear line between editing the project and writing to the bus belong in every view. |
| People used to one tool may find a new one harder than it is ([Polites and Karahanna 2012](https://doi.org/10.2307/41410404)). | Nothing may seem to disappear. Search finds the old panel names. |
| Professional and private users differ less than assumed (Blut et al. 2022). | One look for both. They differ in row density, not in style. |

**Limits.** The models measure opinions about finished software. They say nothing about colors, spacing or corners. Those follow from contrast rules and need tests. We found no study on KNX tools. Several of the classic papers were available to us as abstracts only.

### The Alternatives

Three styles were drawn on the same layout with the same data, each in light and dark.

| | Idea | Why it was or was not chosen |
| --- | --- | --- |
| **A "Clear"** | Calm, tonal, blue accent | Chosen. The main action is the clearest, and it suits both user groups. |
| B "Precise" | Black and white like the app icon, color only for state | Fastest to scan, but cold for occasional users. |
| C "Room" | Dark frame, content on cards, tall rows | States as words are easy to understand. It shows the least, and cards with large corners need extra work in ImGui. |

Three AI reviewers rated a first version from the view of an integrator, a home owner and an implementer. A and B were nearly equal (6.8 and 6.7 of 10), C came to 5. The chosen style takes four things from the others: underlined tabs and neutral address chips as in B, state words in the navigator as in C, and a compact density close to B's rows. **No real users have tested any of this yet.**

## Rules

1. **One primary action per zone.** Only it is filled. Everything else has an outline or sits in a menu. A segmented control or a filter never looks like the primary button.
2. **State leads to its solution.** Connection, pending devices and running operations are in the top bar. A click opens the cause.
3. **State is shape and word.** Programmed is a full dot, pending a half dot, running a triangle pointing down, failed a diamond, unknown an empty ring. In the navigator, programmed devices show only the dot. All others show the word. A hint in Check is a gray square.
4. **Lists show, the inspector edits.** Tables hold no input fields except the selection box. The inspector edits everything that is selected and shows mixed values as such. Editing flags and data types in the group object table goes away only once this works, so that nobody gets slower.
5. **Group instead of repeat.** Group objects stand under their channel.
6. **Three levels, three forms.** Rail for areas, segmented control for views and filters, underlined tabs for the content of one object.
7. **Changed is visible.** A value that is not programmed yet has a pen at the field and in the page list.
8. **Disabled has a reason.** The reason stands next to the control or in its tooltip, on touch as text.
9. **An operation has one place.** Step, progress and Cancel are in the device header. The top bar shows a short form only while another device or area is open. Errors stay until they are dismissed and offer a retry.
10. **Three levels of caution.** A project edit that is one undo step does not ask. A message with Undo appears instead. What cannot be undone, such as deleting a backup, still asks. A restart asks briefly. A reset is red, set apart, and its dialog names the consequences. A destructive button has a red outline and is never the primary button.
11. **Empty views offer the next step.** One sentence and one button.
12. **Never cut what matters.** Addresses, numbers, states and advice stay whole. Descriptive text is shortened first and has a tooltip.
13. **The sending address** comes first and has an outline and an arrow. Green stays reserved for the device state.

### Where the Device State Comes From

If several states apply, the first in this order wins: running, failed, pending, unknown, programmed.

- **Running** and **failed** come from the program queue. Failed ends when the message is dismissed, when programming succeeds, or when the editor closes.
- **Pending** means that at least one part the device needs is not marked as loaded.
- **Unknown** depends on open question 4.

The GUI and MCP use one shared function for this.

## Values

Colors, corner sizes and density are also in [`tokens.json`](visual-language/tokens.json).

### Colors

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `window` | `#ededf0` | `#161618` | Window behind all zones |
| `frame` | `#f0f0f3` | `#232326` | Top bar, rail, navigator, status bar |
| `content` | `#ffffff` | `#1b1b1e` | Workspace and inspector |
| `raised` | `#ffffff` | `#2d2d32` | Menus, dialogs, toasts, sheets |
| `field` | `#ffffff` | `#27272b` | Input fields and drop-downs |
| `line` | `#e1e1e6` | `#313136` | Lines between zones and rows |
| `line-strong` | `#d0d0d7` | `#43434a` | Table header line, outlines of floating surfaces |
| `control-border` | `#7f7f89` | `#868691` | Outline of fields, secondary buttons, checkboxes, set flags and the pills in the top bar |
| `text` | `#1c1c21` | `#f1f1f4` | Names, values, running text |
| `text-muted` | `#5b5b65` | `#a9a9b3` | Labels, units, secondary text, unset flags |
| `text-disabled` | `#8f8f99` | `#6f6f79` | Disabled controls only |
| `hover` | `#e4e4ea` | `#303035` | Hovered item on the frame, disabled fill |
| `row-hover` | `#f4f4f7` | `#232327` | Hovered table row |
| `chip` | `#ebebf0` | `#2c2c31` | Group address chip. On a hovered or selected row the chip uses `content`. |
| `selection` | `#d2e2fa` | `#223c63` | Selected row in navigator and page list |
| `selection-text` | `#0b3f8c` | `#cfe2ff` | Name in a selected navigator row |
| `selection-text-muted` | `#33548a` | `#a9c2e8` | Address and icon in a selected navigator row |
| `row-selection` | `#dfeafb` | `#1d304d` | Selected table row |
| `selection-bar` | `#0a5fd0` | `#7ab2ff` | 3 px bar at the left of a selected table row |
| `focus` | `#0a5fd0` | `#7ab2ff` | Keyboard focus, 2 px, with a gap of 2 px so that it stays visible on the primary button |
| `accent` | `#0a5fd0` | `#7ab2ff` | Active tab line, active rail item, text links |
| `primary` | `#0a5fd0` | `#1a66d2` | Fill of the primary button and checked boxes. In the dark theme with an outline in `accent`. |
| `on-primary` | `#ffffff` | `#ffffff` | Text on primary |
| `accent-weak` | `#eaf1fc` | `#1f2d44` | Chip of a running operation |
| `success` | `#1c7439` | `#63cd83` | Programmed, verified |
| `success-weak` | `#e4f4e9` | `#19321f` | Chip fill |
| `warning` | `#914800` | `#f3ad58` | Pending, changed |
| `warning-weak` | `#fdeeda` | `#38290f` | Chip and pill fill |
| `error` | `#c0261c` | `#ff8a80` | Failed, invalid, destructive |
| `error-weak` | `#fdeae8` | `#40201d` | Chip and notice fill |
| `segment` | `#e4e4ea` | `#2f2f34` | Background of a segmented control |
| `segment-active` | `#ffffff` | `#4a4a52` | Active segment |

Contrast, checked by script for the pairs used in the drafts: primary text at least 7 : 1, all other text at least 4.5 : 1, control outlines, focus and state marks at least 3 : 1. This includes selected and hovered rows. Disabled text is exempt. In the dark theme the primary fill itself reaches less than 3 : 1 on dialogs, which is why it has an outline there. The lines between zones and rows are weaker on purpose and carry no meaning alone.

### Type

XKNX Sans in Regular and Bold (its weight is a semibold), Inconsolata for addresses, data types and times. ImGui measures the line height, not the letter size, so a CSS size has to be converted.

| Role | CSS | ImGui | Face |
| --- | --- | --- | --- |
| Title | 18 px | 21 | Bold |
| Section | 14 px | 16.3 | Bold |
| Body | 13 px | 15.2 | Regular |
| Small | 12 px | 14 | Regular |
| Rail label | 11 px | 12.8 | Regular |
| Technical | 14 px | 14.7 | Inconsolata |

Today's text is 14 in ImGui, which is 12 px in CSS. Body text would become slightly larger.

**Parameter pages are an exception.** Their sizes and line breaks follow the original product dialogs. They take the colors and the focus ring, but keep today's text size and control heights in every density. The simple form in the drafts stands for such a page and does not show its real measures.

### Density

| | Compact | Normal | Touch |
| --- | --- | --- | --- |
| Row | 24 px | 28 px | 44 px |
| Control | 26 px | 28 px | 44 px |
| Body text | 13 px | 13 px | 15 px |
| Device icons in the tree | no | yes | tablet only |

The setting has four choices: Automatic, Compact, Normal and Touch. Automatic is the default and means Normal. It changes to Touch at the first touch, and back only when a browser without touch takes control, so that rows never jump under the finger. A manual choice always wins. The setting applies to the whole app, as all browsers share one view.

### Shape

- Corners: 7 px for controls, 6 px for chips, 10 px for floating surfaces. Pills only in the top bar and for state chips.
- Lines: 1 px between zones and rows. No boxes around groups.
- Shadow: one, for menus, dialogs, toasts and sheets.
- Icons: outline, one set, at least 1.5 px stroke at 100 % scaling, one icon per meaning.
- Charts: six series colors that differ from the state colors. They are chosen in the first step. Colors that are data, such as the color of a lamp, stay as they are.
- Motion: none is needed to understand anything. In the browser every animation costs traffic.

## The Areas

- **Project:** as in the redesign.
- **Check:** findings grouped by cause. Each group says why it matters and offers one action.
- **Catalog:** manufacturers in the navigator, products in the workspace, the product with "Add to Project" in the inspector.
- **Bus:** views in the navigator, telegrams in the workspace, the selected telegram in the inspector. One labeled button starts and stops the recording.
- **Tools:** a list of tasks with one sentence each.
- **Tablet:** the inspector lies above the content and is closed at first.
- **Phone:** list, device and object follow one after the other. Details open as a sheet from below.

| Check | Phone |
| --- | --- |
| ![Check](visual-language/check-light.jpg) | ![Phone](visual-language/phone-device.jpg) |

## Implementation

It stays Dear ImGui. No step changes project files or existing MCP tools. New settings and actions get MCP access in the same pull request, as `AGENTS.md` asks.

Steps 1 to 4 go to `main` and change only the look and shared widgets. They help today's layout as well. Step 5 starts once the new layout is in `main` behind its switch. Rules 2 to 6, 9 and 10 belong to step 5.

1. **Tokens and themes.** One place for all colors and sizes. The new light and dark theme come first in the theme menu. The existing themes stay and get their token values derived from their own colors. The colors in the modules outside `theme.py` move to tokens. A test checks the contrast of the two new themes, another one finds new hard-coded colors. In the new themes the theme window offers sizes but no single colors.
2. **Components.** Button roles, state mark and chip, address chip, segmented control, tab line, notice, empty state. `dialog_buttons` marks its first button as primary, or as destructive when the caller says so. This reaches almost all dialogs at once. The calls that delete or reset something have to be marked one by one. A lone Close button is never primary.
3. **Type and icons.** The roles above and one icon registry. The icon set is changed in one step.
4. **Density.** Compact, normal and touch, scaled with the display.
5. **Areas in the new layout**, in the order of the redesign's roadmap.

Every step has to work in the browser UI, keep the texts translated and have tests.

**Known difficulties**

- The themes are a fixed list in Hello ImGui. The new ones need their own setting.
- ImGui has one border color for all controls. The other lines have to be drawn or pushed.
- A soft shadow needs a small texture drawn in nine parts.
- Paddings may lose their scaling when the theme changes at more than 100 %. This is a suspicion from reading the code and has to be tested.
- Icons exist only in the regular font today, not in the bold one.

## Not Part of This

- The content of parameter pages, which the product data defines.
- New functions, a new layout, or another UI framework.
- Topology, DALI, KNX Secure, Home Assistant, backups and the connection dialogs. They get the tokens and components, but no design of their own here.

## Open Questions

1. Do you want to take over these values and rules, only parts of them, or keep yours? Are there newer drafts?
2. Should the new themes become the default for everyone, or only for new installations?
3. Which icon set? Phosphor (MIT, regular and filled) looks like the best fit. The redesign's draft stays with Font Awesome 4.
4. Can the editor tell "never programmed or read" from "programmed" for every device? The state "unknown" depends on it.
5. Who can test it? We suggest two integrators and two home owners with the same four tasks: find a device, link an object, program a change, find a failed download.
