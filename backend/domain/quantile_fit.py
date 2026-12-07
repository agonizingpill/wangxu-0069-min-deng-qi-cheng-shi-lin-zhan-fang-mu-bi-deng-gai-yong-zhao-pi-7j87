"""Estimate lower, matching and upper photometric envelopes using boosting."""
import numpy as np
from sklearn.ensemble import GradientBoostingRegressor
from domain.photometry import FEATURES,TARGETS
QUANTILES=(.1,.5,.9)
NAMES=("p10","p50","p90")


def _model(target):
    return GradientBoostingRegressor(loss="quantile",alpha=target,n_estimators=70,max_depth=2,
                                     min_samples_leaf=4,random_state=6901)


def _train(rows):
    X=np.array([[row[field] for field in FEATURES] for row in rows])
    return {target:[_model(alpha).fit(X,[row[target] for row in rows]) for alpha in QUANTILES]
            for target in TARGETS}


def _predict(models,profiles):
    query=np.array([[profile[field] for field in FEATURES] for profile in profiles])
    estimates=[{} for _ in profiles]
    for target in TARGETS:
        # Enforce the physical order for independently estimated quantiles.
        values=np.sort(np.vstack([model.predict(query) for model in models[target]]),axis=0)
        for index,slot in enumerate(estimates):
            slot[target]=dict(zip(NAMES,(float(values[rank][index]) for rank in range(len(NAMES))),strict=True))
    return estimates


def fit(profile,rows):
    return {**_predict(_train(rows),[profile])[0],"training_count":len(rows)}


def fit_many(profiles,rows):
    """Estimate every grid tier with a single training pass over the references."""
    return _predict(_train(rows),profiles)
