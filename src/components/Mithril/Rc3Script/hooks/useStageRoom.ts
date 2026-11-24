'use client';

import { useEffect, useMemo, useState } from 'react';
import { fetchRoomReview, type Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import { roomForBackground } from '../utils/roomReview';
import { roomLabels, type RoomLabels } from '../utils/stageMap';
import { useProjectRooms } from './useProjectRooms';

/**
 * Step 4 StageBoard: the page's own words (area and furniture names in its language) for the rooms a direction is staged
 * in, read only, from the same two GET endpoints the Sheets step's room review reads. Words only: where anything is comes
 * from the verified plan. A place with no readable room keeps the plan's own words.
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

/** Room words by place (`location_ref`), for the places whose background is bound to a room. */
export function useStageRooms(
  projectId: string | null,
  backgrounds: ReadonlyArray<{ id: string; matchedLocationId?: string | null }>,
  places: readonly string[],
  language: string
): Record<string, RoomLabels> {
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
    const out: Record<string, RoomLabels> = {};
    for (const { place } of wanted) {
      const words = read[place] ? roomLabels(read[place], language) : null;
      if (words) out[place] = words;
    }
    return out;
  }, [wanted, read, language]);
}
