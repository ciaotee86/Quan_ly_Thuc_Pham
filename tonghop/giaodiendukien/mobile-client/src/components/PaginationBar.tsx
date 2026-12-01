import { useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

export interface PaginationState<T> {
  page: number;
  pageSize: number;
  totalItems: number;
  totalPages: number;
  startIndex: number;
  endIndex: number;
  pagedItems: T[];
  setPage: (nextPage: number) => void;
}

export function usePagination<T>(items: readonly T[], pageSize = 8): PaginationState<T> {
  const [page, setPageState] = useState(1);
  const totalItems = items.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);

  useEffect(() => {
    if (page !== safePage) {
      setPageState(safePage);
    }
  }, [page, safePage]);

  const startIndex = (safePage - 1) * pageSize;
  const endIndex = Math.min(startIndex + pageSize, totalItems);

  const pagedItems = useMemo(
    () => items.slice(startIndex, endIndex),
    [items, startIndex, endIndex],
  );

  const setPage = (nextPage: number) => {
    const clamped = Math.min(Math.max(1, nextPage), totalPages);
    setPageState(clamped);
  };

  return {
    page: safePage,
    pageSize,
    totalItems,
    totalPages,
    startIndex,
    endIndex,
    pagedItems,
    setPage,
  };
}

interface PaginationBarProps {
  page: number;
  totalPages: number;
  totalItems: number;
  startIndex: number;
  endIndex: number;
  onPageChange: (page: number) => void;
}

export function PaginationBar({
  page,
  totalPages,
  totalItems,
  startIndex,
  endIndex,
  onPageChange,
}: PaginationBarProps) {
  if (totalPages <= 1) return null;

  return (
    <div className="mob-pagination-bar" role="navigation" aria-label="Phân trang danh sách">
      <button
        type="button"
        className="btn btn-secondary"
        style={{ minHeight: 38, padding: '0 12px', fontSize: 13 }}
        disabled={page <= 1}
        onClick={() => onPageChange(page - 1)}
      >
        <ChevronLeft size={15} aria-hidden="true" />
        <span>Trước</span>
      </button>

      <div className="mob-pagination-info mono-num">
        <span>
          Trang <strong>{page}</strong>/{totalPages}
        </span>
        <span className="t-micro">
          ({startIndex + 1}–{endIndex} / {totalItems})
        </span>
      </div>

      <button
        type="button"
        className="btn btn-secondary"
        style={{ minHeight: 38, padding: '0 12px', fontSize: 13 }}
        disabled={page >= totalPages}
        onClick={() => onPageChange(page + 1)}
      >
        <span>Sau</span>
        <ChevronRight size={15} aria-hidden="true" />
      </button>
    </div>
  );
}
