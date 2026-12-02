"use client";

import { useEffect, useRef } from "react";
import type { Map as LeafletMap, Marker as LeafletMarker } from "leaflet";

export type MapPlace = { id:number; branch_name:string; town_city:string; postcode:string; latitude?:number|null; longitude?:number|null };
export function hasCoordinates(place:MapPlace): place is MapPlace & {latitude:number;longitude:number} {
  return typeof place.latitude === "number" && Number.isFinite(place.latitude) && place.latitude >= 49 && place.latitude <= 61 && typeof place.longitude === "number" && Number.isFinite(place.longitude) && place.longitude >= -9 && place.longitude <= 2;
}

export default function ResultsMap({places,selected,onSelect}:{places:MapPlace[];selected:number|null;onSelect:(id:number)=>void}) {
  const container=useRef<HTMLDivElement>(null);
  const map=useRef<LeafletMap|null>(null);
  const markers=useRef(new Map<number,LeafletMarker>());
  useEffect(()=>{
    let cancelled=false;
    let instance:LeafletMap|null=null;
    const markerSet=markers.current;
    const valid=places.filter(hasCoordinates);
    if(!container.current || !valid.length) return;
    void import("leaflet").then(L=>{
      if(cancelled || !container.current) return;
      instance=L.map(container.current,{scrollWheelZoom:false}).setView([valid[0].latitude,valid[0].longitude],12);
      map.current=instance;
      const tileUrl=process.env.NEXT_PUBLIC_MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
      L.tileLayer(tileUrl,{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(instance);
      const bounds=L.latLngBounds([]);
      valid.forEach(place=>{
        const point=L.latLng(place.latitude,place.longitude);
        const marker=L.marker(point,{icon:L.divIcon({className:"directory-map-marker",html:'<span aria-hidden="true"></span>',iconSize:[28,34],iconAnchor:[14,33]})});
        const popup=document.createElement("div"); const title=document.createElement("strong"); const address=document.createElement("span");
        title.textContent=place.branch_name; address.textContent=`${place.town_city}, ${place.postcode}`; popup.append(title,address);
        marker.bindPopup(popup); marker.on("click",()=>onSelect(place.id)); marker.addTo(instance!); markerSet.set(place.id,marker); bounds.extend(point);
      });
      if(valid.length>1) instance.fitBounds(bounds,{padding:[35,35],maxZoom:14});
    });
    return ()=>{cancelled=true;markerSet.clear();instance?.remove();if(map.current===instance)map.current=null;};
  },[places,onSelect]);
  useEffect(()=>{if(selected===null)return;const marker=markers.current.get(selected);if(marker && map.current){map.current.panTo(marker.getLatLng());marker.openPopup();}},[selected]);
  return <div className="directory-map" ref={container} aria-label="Interactive map of funeral director locations"/>;
}
