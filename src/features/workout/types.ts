import type { Tracking } from './calisthenics';
import type { Item } from '../exercises/types';

export type WorkoutExercise = Item & { substituted_from?: Item; repeat_tracking?: Tracking };

export type Workout = {
    id?: number;
    revision?: number;
    routine_id?: number | null;
    name: string;
    performed_on: string;
    body_weight?: number | null;
    note?: string | null;
    started_at?: string | null;
    completed_at?: string | null;
    duration_seconds?: number | null;
    completed?: boolean;
    tracks_set_completion?: boolean;
    exercises: WorkoutExercise[];
};
