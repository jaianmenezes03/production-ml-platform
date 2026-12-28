import { useSearchParams } from "react-router";

/** The choices of a page, in its address, so that a view can be shared. An unknown value is ignored. */
export function useView() {
  const [search, setSearch] = useSearchParams();
  return {
    search,
    pick: <Value extends string>(name: string, values: readonly [Value, ...Value[]]): Value =>
      values.find((value) => value === search.get(name)) ?? values[0],
    /** The address with some choices changed. Null takes one away. */
    link: (changes: Record<string, string | null>): string => {
      const next = new URLSearchParams(search);
      for (const [name, value] of Object.entries(changes)) {
        if (value === null) next.delete(name);
        else next.set(name, value);
      }
      return `?${next.toString()}`;
    },
    change: (changes: Record<string, string | null>) => {
      setSearch(
        (current) => {
          const next = new URLSearchParams(current);
          for (const [name, value] of Object.entries(changes)) {
            if (value === null) next.delete(name);
            else next.set(name, value);
          }
          return next;
        },
        { replace: true, preventScrollReset: true },
      );
    },
  };
}
