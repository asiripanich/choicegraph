# A map under the results

**Press Base map, on any map of the [browser app](ui.md), to see where the zones and the roads are.** The choice holds for every map: [where a scenario changes something](ui-map.md),
[the roads and the transit lines](ui-roads.md) and [the day of a household](ui-results.md).

```{raw} html
:file: _generated/showcase/video-base-map.html
```

![The Results tab on its map of Brisbane with the quiet map under it: pale water, parks and roads, the names of places over the blue suburbs, and the menu Base map with its five choices](ui-base-map.png)

| Pick | What it is | Internet |
|---|---|---|
| **None** | the zones alone, as at first, light or dark as the app is | no |
| **Quiet** | choicegraph's own map, light or dark as [the app](ui-look.md) is: water, parks, roads and names in a few pale colours, so that the colours of a result stay what their key says | once, to get it |
| **Quiet, dark** | the same at night, in a light app: the largest numbers shine, and the key turns with the map. A dark app has **Quiet, light** here | once, to get it |
| **OpenStreetMap** | its well-known map, made pale: more detail, and more colour under yours | while you look |
| **Your own address** | a map that your office or a provider offers | while you look |

The map stays off until you pick one, and your browser remembers which. OpenStreetMap and your own address stay light in a dark app, with the key and the list beside them.

## Get the quiet map

Pick **Quiet** and press **Get the map**. choicegraph cuts your region, and some room around it, out of the open files of [Overture Maps](https://overturemaps.org), which are made from
OpenStreetMap, and keeps it in the project's folder as `.choicegraph/quiet_map.json.gz`. From then on it works without the internet, and nobody is asked for anything.

| Region | Reads | Keeps | Time |
|---|---|---|---|
| Brisbane and its surroundings | 410 MB | 4 MB | 21 to 28 s |
| The whole San Francisco Bay Area | 660 MB | 8 MB | 33 to 38 s |

These are of a machine in the cloud with a fast connection. At home the reading takes as long as a download of that size.

- **A computer without the internet** can have it too: copy the file from another one into the same folder of the project.
- **A project that extends another** shows the map of the other one, while it has none of its own.
- **For newer roads**, delete the file and get it again. It is no part of the model: no run reads it, and none becomes stale.
- **A region of more than 100,000 square kilometres** has no small streets on it, so that the page stays quick.

![The same map at night: suburbs with a larger change shine in a lighter blue on a dark city, and so does the key](ui-base-map-dark.png)

## A map from your own address

Many offices have a map server, and many providers sell one. Pick **Your own address** and write where its pictures are, with `{z}`, `{x}` and `{y}` for the zoom and the place of each:

```text
https://maps.example.com/light/{z}/{x}/{y}.png?key=YOUR_KEY
```

Say whose map it is, as most owners ask for a credit; it stands in the corner. A map with strong colours changes how yours look: leave **Make it pale** ticked then.
The address stays in this browser, with any key in it, and is in no file of the project.

## When there is no map

The corner of the map says why.

- **It has to know where on the earth the zones are.** A file in degrees, or in the coordinates of web maps, says that by itself. For other flat maps, such as UTM or
  State Plane, install pyproj beside choicegraph: `pip install pyproj`.
- **OpenStreetMap, or your address, does not answer**: is there a connection to the internet?
- **[In a browser tab](in-your-browser.md)** the quiet map can't be fetched, as a tab can't read such files. The others work.

## What is sent

Nothing of your model. For the quiet map, the store of Overture Maps sees which parts of its files are read, so about where your region is. For the other two, their
server sees which place you look at.
