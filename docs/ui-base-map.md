# A map under the results

**A quiet map of the place lies under every map of [the app](ui.md), so you see where the zones and the roads are.** Press the layers button, at the top right of the map, and pick another under **Base map**, or none. The choice holds for every map: [where a scenario changes something](ui-map.md),
[the roads and the transit lines](ui-roads.md) and [the day of a household](ui-results.md).

```{raw} html
:file: _generated/showcase/video-base-map.html
```

![The Results tab on its map of Brisbane with the quiet map under it: pale water, parks and roads, the names of places over the blue suburbs, and the open layers menu with its five base maps](ui-base-map.png)

| Pick | What it is | Who is asked for it |
|---|---|---|
| **None** | the zones alone, light or dark as the app is | nobody |
| **Quiet**, at first | water, parks, roads and names in a few pale colours, so that the colours of a result stay what their key says; light or dark as [the app](ui-look.md) is | openfreemap.org |
| **Quiet, dark** | the same at night, in a light app: the largest numbers shine, and the key turns with the map. A dark app has **Quiet, light** here | openfreemap.org |
| **OpenStreetMap** | its well-known map, made pale: more detail, and more colour under yours | openstreetmap.org |
| **Your own address** | a map that your office or a provider offers | that address |

Your browser remembers what you pick, **None** too. OpenStreetMap and your own address stay light in a dark app, with the key and the list beside them.

## The quiet map

It covers the whole world, shows more as you zoom in, down to the smallest streets, and needs no key. Its shapes are OpenStreetMap's, which
[OpenFreeMap](https://openfreemap.org) gives away as map tiles, and choicegraph paints them in colours that leave yours alone. It works in the app that you install,
in [the no-install version](in-your-browser.md), on a phone and [in an AI chat](ai-chat.md#roads-and-lines-on-a-map).

![The same map at night: suburbs with a larger change shine in a lighter blue on a dark city, and so does the key](ui-base-map-dark.png)

## A map from your own address

Many offices have a map server, and many providers sell one. Pick **Your own address** and write where its pictures are, with `{z}`, `{x}` and `{y}` for the zoom and the place of each:

```text
https://maps.example.com/light/{z}/{x}/{y}.png?key=YOUR_KEY
```

Say whose map it is, as most owners ask for a credit; it stands in the corner, where the button **ⓘ** shows every credit. A map with strong colours changes how yours look: leave **Make it pale** ticked then.
The address stays in this browser, with any key in it, and is in no file of the project.

## When there is no map

The corner of the map says why once you have picked one. Before that, the zones are there without a map, and the layers menu says why.

- **It has to know where on the earth the zones are.** A file in degrees, or in the coordinates of web maps, says that by itself. For other flat maps, such as UTM or
  State Plane, install pyproj beside choicegraph: `pip install pyproj`.
- **OpenFreeMap, OpenStreetMap or your address does not answer**: is there a connection to the internet? All three need one, and the free two promise no
  service. Your results stay on the screen without a map.

## What is sent

Nothing of your model. The server of the map sees which place you look at, as with any map on the web: openfreemap.org as soon as a map opens, as the quiet map is there at first. Pick **None**, and nobody is
asked for anything.
