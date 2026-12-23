import {
  ColorGeometryInstanceAttribute, GeometryInstance, PerInstanceColorAppearance, PolygonGeometry, Primitive,
  CallbackProperty, Cartesian2, Cartesian3, Color, Credit, CustomDataSource, EllipsoidTerrainProvider, GeoJsonDataSource, ImageryLayer,
  LabelStyle, Material, NearFarScalar, PointPrimitiveCollection, PolylineCollection, PolylineGlowMaterialProperty, ScreenSpaceEventType, TileMapServiceImageryProvider,
  UrlTemplateImageryProvider, VerticalOrigin, Viewer, WebMercatorTilingScheme, buildModuleUrl, defined, DistanceDisplayCondition, Math as CMath,
} from "cesium";
import "cesium/Build/Cesium/Widgets/widgets.css";

const LAMP = Color.fromCssColorString("#ffb454");
const NEWS = Color.fromCssColorString("#5fb8d6");
const IDLE = Color.fromCssColorString("#8fb0c8").withAlpha(0.28);
const CLEAR = Color.WHITE.withAlpha(0.004); // almost invisible, but still clickable
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

export async function makeGlobe(onPick) {
  const viewer = new Viewer("globe", {
    baseLayer: ImageryLayer.fromProviderAsync(TileMapServiceImageryProvider.fromUrl(buildModuleUrl("Assets/Textures/NaturalEarthII"))),
    terrainProvider: new EllipsoidTerrainProvider(), creditContainer: "credits",
    animation: false, timeline: false, baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
    navigationHelpButton: false, fullscreenButton: false, infoBox: false, selectionIndicator: false, requestRenderMode: true,
  });
  const { scene, camera } = viewer;
  viewer.imageryLayers.get(0).brightness = 0.25;
  viewer.imageryLayers.addImageryProvider(new UrlTemplateImageryProvider({
    url: "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_Black_Marble/default/2016-01-01/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png",
    tilingScheme: new WebMercatorTilingScheme(), maximumLevel: 8, credit: new Credit("City lights: NASA GIBS / Black Marble"),
  }));
  Object.assign(viewer.imageryLayers.get(1), { brightness: 0.95, contrast: 1.5, saturation: 0.55 });
  scene.globe.baseColor = Color.fromCssColorString("#07121b");
  scene.globe.enableLighting = false;
  scene.skyAtmosphere.brightnessShift = -0.2;
  viewer.cesiumWidget.screenSpaceEventHandler.removeInputAction(ScreenSpaceEventType.LEFT_DOUBLE_CLICK);
  camera.setView({ destination: Cartesian3.fromDegrees(-48, 30, 2.1e7) });

  // Countries: outlines always, filled in when the news layer is on. One batched shape, coloured per country.
  const shapes = await GeoJsonDataSource.load("/data/countries.geojson");
  const isos = [], instances = [];
  const borders = scene.primitives.add(new PolylineCollection());
  const faint = Material.fromType("Color", { color: Color.fromCssColorString("#7f9bb0").withAlpha(0.35) });
  for (const e of shapes.entities.values) {
    if (!e.polygon) continue;
    const iso = e.properties.ADM0_A3.getValue(), hierarchy = e.polygon.hierarchy.getValue();
    borders.add({ positions: hierarchy.positions.map((q) => Cartesian3.multiplyByScalar(q, 1.0008, new Cartesian3())), width: 1, material: faint });
    instances.push(new GeometryInstance({
      id: { iso, part: isos.length },
      geometry: new PolygonGeometry({ polygonHierarchy: hierarchy, height: 5000, vertexFormat: PerInstanceColorAppearance.FLAT_VERTEX_FORMAT }),
      attributes: { color: ColorGeometryInstanceAttribute.fromColor(CLEAR) },
    }));
    isos.push(iso);
  }
  const areas = scene.primitives.add(new Primitive({ geometryInstances: instances, releaseGeometryInstances: false,
    appearance: new PerInstanceColorAppearance({ flat: true, translucent: true }) }));
  const ids = instances.map((x) => x.id);

  const bars = new CustomDataSource("spend");
  viewer.dataSources.add(bars);

  const dots = scene.primitives.add(new PointPrimitiveCollection());
  const size = [];
  const redraw = () => scene.requestRender();

  scene.canvas.addEventListener("click", (ev) => {
    const at = new Cartesian2(ev.offsetX, ev.offsetY);
    const hits = scene.drillPick(at, 6);
    const dot = hits.find((h) => h.primitive && Number.isInteger(h.id));
    if (dot && camera.positionCartographic.height < 6e6) return onPick({ person: dot.id });
    const area = hits.find((h) => defined(h.id) && h.id.iso);
    if (area) onPick({ iso: area.id.iso });
  });

  let spinning = null, waiting = null;
  return {
    addPeople(rows) {
      const scale = new NearFarScalar(4e5, 2.4, 1.6e7, 0.75);
      for (let i = 0; i < rows.length / 3; i++) {
        size.push(Math.min(5.5, Math.max(1.6, 3 * (rows[3 * i + 2] / 1.5e5) ** 0.35)));
        dots.add({ id: i, position: Cartesian3.fromDegrees(rows[3 * i], rows[3 * i + 1], 9000), color: IDLE, pixelSize: size[i], scaleByDistance: scale });
      }
      redraw();
    },
    light(ids) {
      const on = new Set(ids);
      for (let i = 0; i < dots.length; i++) {
        const d = dots.get(i), hit = on.has(i);
        d.color = hit ? LAMP.withAlpha(0.95) : IDLE;
        d.pixelSize = size[i] * (hit ? 1.15 : 0.8);
      }
      redraw();
    },
    spend(rows) {
      bars.entities.removeAll();
      const top = Math.max(...rows.map((r) => r.spend), 1);
      const start = performance.now();
      const named = new Set([...rows].sort((a, b) => b.spend - a.spend).slice(0, 4).map((r) => r.iso));
      for (const r of rows) {
        const height = 2.5e5 + 2.6e6 * (r.spend / top);
        const tip = (k) => Cartesian3.fromDegrees(r.lon, r.lat, height * k);
        const grow = () => (calm ? 1 : Math.min(1, (performance.now() - start) / 700));
        const bar = bars.entities.add({
          position: tip(1),
          polyline: { positions: new CallbackProperty(() => [Cartesian3.fromDegrees(r.lon, r.lat, 0), tip(grow())], false), width: 12,
            material: new PolylineGlowMaterialProperty({ color: LAMP, glowPower: 0.28 }), arcType: 0 },
          label: { text: `${r.name}\n${r.text}`, font: "600 13px 'Archivo Variable', sans-serif", fillColor: Color.WHITE, outlineColor: Color.BLACK,
            outlineWidth: 4, style: LabelStyle.FILL_AND_OUTLINE, verticalOrigin: VerticalOrigin.BOTTOM, pixelOffset: new Cartesian2(0, -6),
            distanceDisplayCondition: new DistanceDisplayCondition(0, named.has(r.iso) ? 4e7 : 7e6) },
        });
        bar.iso = r.iso;
      }
      const tick = () => { redraw(); if (performance.now() - start < 900) requestAnimationFrame(tick); };
      tick();
    },
    news(countries, on) {
      if (!areas.ready) { // the shapes are built in the background
        redraw();
        clearTimeout(waiting);
        waiting = setTimeout(() => this.news(countries, on), 100);
        return;
      }
      clearTimeout(waiting);
      const top = Math.max(...Object.values(countries).map((c) => c.average), 1e-9);
      isos.forEach((iso, k) => {
        const c = countries[iso];
        const fill = on && c ? NEWS.withAlpha(0.15 + 0.55 * Math.sqrt(c.average / top)) : CLEAR;
        areas.getGeometryInstanceAttributes(ids[k]).color = ColorGeometryInstanceAttribute.toValue(fill);
      });
      redraw();
    },
    show(layer, on) {
      if (layer === "people") dots.show = on;
      if (layer === "spend") bars.show = on;
      redraw();
    },
    fly(lon, lat, height = 4.2e6) {
      camera.flyTo({ destination: Cartesian3.fromDegrees(lon, lat - height / 9e5, height), duration: calm ? 0 : 1.6,
        orientation: { heading: 0, pitch: CMath.toRadians(-78), roll: 0 } });
    },
    spin(on) {
      if (spinning) spinning();
      spinning = null;
      if (on) spinning = scene.postRender.addEventListener(() => { camera.rotate(Cartesian3.UNIT_Z, -0.0011); redraw(); });
      redraw();
    },
  };
}
