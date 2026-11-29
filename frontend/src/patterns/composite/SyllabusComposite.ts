import type { BackendTopic } from '../../services/api';

/**
 * Milestone 2.9: Syllabus Coverage Tracking & Note Taking
 * Patterns 22 & 23: Composite Pattern + Iterator Pattern
 */
export interface SyllabusComponent {
  getTotalWeightage(): number;
  getCompletedWeightage(): number;
  getTotalCount(): number;
  getCompletedCount(): number;
}

export class TopicLeafNode implements SyllabusComponent {
  private readonly topic: BackendTopic;

  constructor(topic: BackendTopic) {
    this.topic = topic;
  }

  public getTotalWeightage(): number {
    return Number(this.topic.weightage_pct ?? 0);
  }

  public getCompletedWeightage(): number {
    return this.topic.is_completed ? this.getTotalWeightage() : 0;
  }

  public getTotalCount(): number {
    return 1;
  }

  public getCompletedCount(): number {
    return this.topic.is_completed ? 1 : 0;
  }
}

export class SyllabusTopicIterator implements Iterable<BackendTopic> {
  private readonly ordered: BackendTopic[];

  constructor(topics: BackendTopic[]) {
    this.ordered = [...topics].sort(
      (a, b) => a.sequence_no - b.sequence_no || a.topic_id - b.topic_id
    );
  }

  public [Symbol.iterator](): Iterator<BackendTopic> {
    let index = 0;
    const items = this.ordered;
    return {
      next(): IteratorResult<BackendTopic> {
        if (index < items.length) {
          return { value: items[index++], done: false };
        }
        return { value: undefined as unknown as BackendTopic, done: true };
      },
    };
  }
}

export class CourseSyllabusComposite implements SyllabusComponent {
  private readonly children: SyllabusComponent[] = [];

  constructor(topics: BackendTopic[] = []) {
    for (const topic of new SyllabusTopicIterator(topics)) {
      this.children.push(new TopicLeafNode(topic));
    }
  }

  public add(node: SyllabusComponent): void {
    this.children.push(node);
  }

  public getTotalWeightage(): number {
    return Math.round(this.children.reduce((sum, c) => sum + c.getTotalWeightage(), 0) * 100) / 100;
  }

  public getCompletedWeightage(): number {
    return Math.round(this.children.reduce((sum, c) => sum + c.getCompletedWeightage(), 0) * 100) / 100;
  }

  public getTotalCount(): number {
    return this.children.reduce((sum, c) => sum + c.getTotalCount(), 0);
  }

  public getCompletedCount(): number {
    return this.children.reduce((sum, c) => sum + c.getCompletedCount(), 0);
  }

  public getCoveragePercent(): number | null {
    const total = this.getTotalCount();
    if (total === 0) return null;
    const totalW = this.getTotalWeightage();
    if (totalW <= 0) {
      return Math.round((this.getCompletedCount() / total) * 1000) / 10;
    }
    return Math.round((this.getCompletedWeightage() / totalW) * 1000) / 10;
  }
}
