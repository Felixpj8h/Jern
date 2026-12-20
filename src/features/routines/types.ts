import type { Item } from '../exercises/types';

export type Routine = {
    scheduled_on?: string;
    id: number;
    name: string;
    folder_id?: number | null;
    exercises: Item[];
};

export type RoutineGroup = {
    id: number | null;
    name: string;
    routines: Routine[];
};

export type Folder = RoutineGroup & { id: number };

export function isRoutineFolder(group: RoutineGroup): group is Folder {
    return group.id !== null;
}
