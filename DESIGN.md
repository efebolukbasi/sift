# Sift desktop

The [desktop design file](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI) contains the component library, notebook views, research workspace and run controls. The reference viewport is 1440 × 900.

| Region                | Measurement |
| --------------------- | ----------- |
| Title bar             | 44 px       |
| Sidebar               | 224 px      |
| Activity              | 336 px      |
| Content inset         | 40 px       |
| Control radius        | 8 px        |
| Cell and chart radius | 10 px       |
| Dialog radius         | 12 px       |

Geist sets the interface and Geist Mono sets code and tabular metrics. Near-black surfaces distinguish the notebook from navigation and activity. Pale line patterns distinguish chart series. Status dots always have a text equivalent.

The three example branches share the same seeded input. Their charts and measurements are read from Jupyter display outputs. A replay uses the saved notebook and its cell execution metadata. New projects open on the research question and its local inputs. The notebook inspector follows the selected task. Role-model overrides expand inside run setup.

## Research workbench

The question composer opens a project with optional files, folders and source URLs. At the desktop reference size, the research tree starts at 284 px, with a 316 px context panel and 32 px content insets. Each row links a role, status, finding and spend to its work. Selecting a researcher opens Sources, selecting a reviewer opens Activity, and selecting Lead or an approach opens Ledger.

- [Question composer](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-157)
- [Lead thread and context](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-432)
- [Approach notebook](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-750)
- [Source discovery](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-1067)
- [Review and replication](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-1379)
- [Graph view](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=30-1688)
- [Agent tree states and cost precision](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=37-90)
- [Project model, role overrides and evidence verdict](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=40-244)

Each task row shows confirmed model spend with up to nine decimal places. Reserved and unconfirmed amounts appear on a separate line. A failed, rejected or blocked task shows its recorded diagnostic ahead of earlier findings. Select the task to read the full diagnostic.

Paid run setup shows the project's chosen model and the number of active role overrides. Resuming a run keeps its original assignments. The report opens with its evidence verdict, reason and links to the supporting ledger entries.

## Reference screens

- [Empty state](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-2)
- [Notebook and activity](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-74)
- [Branch overview](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-246)
- [Compare branches](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-367)
- [Settings and providers](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-478)
- [Command palette](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=4-583)
- [New project and starter](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=24-187)
- [Research workspace](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=25-4)
- [Run setup](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=19-234)
- [Saved-key access during run setup and connection testing](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=39-244)
- [Role model overrides](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=24-3)
- [Research graph](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=19-2)
- [Results ledger](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=20-5)
- [Cited report](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=20-190)
- [Paper simulation](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=19-442)
- [Paper account](https://www.figma.com/design/eYLNKPDydVXwbpQfEcwbx3/Sift-Desktop-UI?node-id=20-372)

The [live sensor notebook](docs/screenshots/sensor-experiment.png) shows the local model’s completed run and its captured errors for both filters.
