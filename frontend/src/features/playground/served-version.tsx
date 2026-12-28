import { TextLink } from "@/components/ui/text-link";
import type { PredictionAnswer } from "@/api/contract";
import { useHistory } from "@/evidence/use-history";

/** Finds the version that answered in the recorded results. The digest has to be the same. */
export function ServedVersion({ model }: { model: PredictionAnswer["model"] }) {
  const { data: history } = useHistory();
  const name = `${model.name} ${model.version}`;
  if (history === undefined) return name;
  const recorded =
    history.model_name === model.name &&
    history.versions.some(
      ({ version, digest }) => version === model.version && digest === model.digest,
    );
  return recorded ? (
    <TextLink to={`/registry/versions/${model.version}`}>{name}</TextLink>
  ) : (
    <>
      {name}
      <span className="text-ink-secondary block text-xs font-normal">
        It is not in the recorded registry
      </span>
    </>
  );
}
