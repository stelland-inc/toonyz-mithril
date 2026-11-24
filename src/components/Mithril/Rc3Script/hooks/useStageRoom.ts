'use client';

import { useEffect, useMemo, useState } from 'react';
import { fetchRoomReview, type Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import { roomForBackground } from '../utils/roomReview';
import { roomLayout, type RoomLayout } from '../utils/stageMap';
import { useProjectRooms } from './useProjectRooms';

/**
 * Step 4 staging map: the approved room layouts of the places a direction is staged in, read only (the same two GET
 * endpoints the Sheets step's room review reads). A place with no room, a room that may not be read here, or a review
 * that is switched off simply has no layout: the map then says it has no floor plan.
 */

const reviews = new Map<string, Promise<Rc3BibleRoomReview | null>>();

function loadReview(root: string, envId: string, roomId: string): Promise<Rc3BibleRoomReview | null> {
  const key = `${root}|${envId}|${roomId}`;
  let pending = reviews.get(key);
  if (!pending) {
    pending = fetchRoomReview(root, envId, roomId).catch(() => {
      reviews.delete(key); // a later visit may read it
      return null;
    });
    reviews.set(key, pending);
  }
  return pending;
}

/** Tests only: forget every layout read so far. */
export function forgetStageRooms(): void {
  reviews.clear();
}

/** Room layouts by place (`location_ref`), for the places whose background is bound to a room. */
export function useStageRooms(
  projectId: string | null,
  backgrounds: ReadonlyArray<{ id: string; matchedLocationId?: string | null }>,
  places: readonly string[],
  language: string
): Record<string, RoomLayout> {
  const { rooms } = useProjectRooms(places.length > 0 ? projectId : null);
  const [read, setRead] = useState<Record<string, Rc3BibleRoomReview>>({});
  const wanted = useMemo(
    () =>
      places.flatMap((place) => {
        const background = backgrounds.find((bg) => bg.matchedLocationId === place);
        const room = background ? roomForBackground(rooms, background.id) : null;
        return room ? [{ place, room }] : [];
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- places is compared by its contents
    [places.join('|'), backgrounds, rooms]
  );

  useEffect(() => {
    let live = true;
    for (const { place, room } of wanted) {
      void loadReview(room.root, room.envId, room.roomId).then((review) => {
        if (live && review) setRead((prev) => ({ ...prev, [place]: review }));
      });
    }
    return () => {
      live = false;
    };
  }, [wanted]);

  return useMemo(() => {
    const out: Record<string, RoomLayout> = {};
    for (const { place } of wanted) {
      const layout = read[place] ? roomLayout(read[place], language) : null;
      if (layout) out[place] = layout;
    }
    return out;
  }, [wanted, read, language]);
}
