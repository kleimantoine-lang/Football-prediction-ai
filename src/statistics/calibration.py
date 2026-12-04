
"""
Calibration des probabilités avec la méthode Platt.

Ce module transforme les probabilités brutes du moteur de prédiction
en probabilités calibrées à partir de résultats historiques.

Un calibrateur distinct peut être utilisé pour chaque compétition
et chaque marché.
"""

from pathlib import Path
import joblib
import numpy as np

from sklearn.linear_model import LogisticRegression


class PlattCalibrator:
    """
    Calibrateur Platt basé sur une régression logistique.

    Il apprend à corriger les probabilités brutes à partir
    de prédictions historiques et de leurs résultats réels.
    """

    def __init__(self, min_samples=100):
        self.min_samples = min_samples
        self.model = None
        self.is_fitted = False
        self.training_samples = 0

    @staticmethod
    def _prepare_probabilities(probabilities):
        """Vérifie et prépare les probabilités."""
        probabilities = np.asarray(probabilities, dtype=float)

        if probabilities.ndim != 1:
            raise ValueError(
                "Les probabilités doivent être une liste à une dimension."
            )

        if len(probabilities) == 0:
            raise ValueError("Aucune probabilité fournie.")

        if not np.all(np.isfinite(probabilities)):
            raise ValueError("Les probabilités contiennent des valeurs invalides.")

        if np.any(probabilities < 0) or np.any(probabilities > 1):
            raise ValueError("Les probabilités doivent être comprises entre 0 et 1.")

        # Évite les valeurs infinies lors du calcul du logarithme.
        return np.clip(probabilities, 0.0001, 0.9999)

    @staticmethod
    def _to_logits(probabilities):
        """Transforme les probabilités en logits."""
        return np.log(probabilities / (1 - probabilities)).reshape(-1, 1)

    def fit(self, probabilities, outcomes):
        """
        Entraîne le calibrateur.

        probabilities : probabilités historiques prédites par le moteur.
        outcomes      : résultats réels (0 ou 1).

        Attention : utiliser uniquement des prédictions historiques
        réalisées sans connaître le résultat du match concerné.
        """

        probabilities = self._prepare_probabilities(probabilities)
        outcomes = np.asarray(outcomes, dtype=int)

        if len(probabilities) != len(outcomes):
            raise ValueError(
                "Le nombre de probabilités et de résultats doit être identique."
            )

        if not np.all(np.isin(outcomes, [0, 1])):
            raise ValueError("Les résultats doivent uniquement contenir 0 ou 1.")

        if len(probabilities) < self.min_samples:
            raise ValueError(
                f"Pas assez de données : {len(probabilities)} disponibles, "
                f"{self.min_samples} nécessaires."
            )

        if len(np.unique(outcomes)) < 2:
            raise ValueError(
                "Les données doivent contenir des résultats positifs et négatifs."
            )

        X = self._to_logits(probabilities)

        self.model = LogisticRegression(
            C=1.0,
            solver="lbfgs",
            max_iter=1000
        )

        self.model.fit(X, outcomes)

        self.is_fitted = True
        self.training_samples = len(probabilities)

        return self

    def predict(self, probabilities):
        """
        Retourne les probabilités calibrées.
        Accepte une probabilité unique ou une liste.
        """

        if not self.is_fitted:
            raise RuntimeError(
                "Le calibrateur n'a pas encore été entraîné."
            )

        probabilities = np.asarray(probabilities, dtype=float)
        single_value = probabilities.ndim == 0

        if single_value:
            probabilities = probabilities.reshape(1)

        probabilities = self._prepare_probabilities(probabilities)
        X = self._to_logits(probabilities)

        calibrated = self.model.predict_proba(X)[:, 1]

        if single_value:
            return float(calibrated[0])

        return calibrated

    def save(self, path):
        """Enregistre le calibrateur sur le disque."""

        if not self.is_fitted:
            raise RuntimeError(
                "Impossible d'enregistrer un calibrateur non entraîné."
            )

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        joblib.dump(
            {
                "model": self.model,
                "min_samples": self.min_samples,
                "training_samples": self.training_samples,
                "is_fitted": self.is_fitted,
                "method": "Platt Scaling"
            },
            path
        )

    @classmethod
    def load(cls, path):
        """Recharge un calibrateur enregistré."""

        path = Path(path)

        if not path.exists():
            raise FileNotFoundError(
                f"Calibrateur introuvable : {path}"
            )

        data = joblib.load(path)

        calibrator = cls(
            min_samples=data["min_samples"]
        )

        calibrator.model = data["model"]
        calibrator.training_samples = data["training_samples"]
        calibrator.is_fitted = data["is_fitted"]

        return calibrator



class CalibrationRegistry:
    """
    Gère les calibrateurs par compétition et par marché.
    Enregistre le registre complet dans un seul fichier.
    """

    def __init__(self):
        self.calibrators = {}

    @staticmethod
    def _make_key(competition, market):
        return (competition.strip(), market.strip().lower())

    def add(self, competition, market, calibrator):
        if not calibrator.is_fitted:
            raise ValueError("Le calibrateur doit être entraîné.")

        key = self._make_key(competition, market)
        self.calibrators[key] = calibrator

    def predict(self, competition, market, probability):
        key = self._make_key(competition, market)
        calibrator = self.calibrators.get(key)

        if calibrator is None:
            return float(probability)

        return calibrator.predict(probability)

    def save(self, directory="models/calibrators"):
        """Enregistre tous les calibrateurs dans un seul fichier."""

        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)

        path = directory / "registry.joblib"

        joblib.dump(
            {
                "calibrators": self.calibrators,
                "method": "Platt Scaling"
            },
            path
        )

        print(f"Registre enregistré : {path}")
        print(f"Nombre de calibrateurs : {len(self.calibrators)}")

    def load_all(self, directory="models/calibrators"):
        """Recharge le registre complet."""

        path = Path(directory) / "registry.joblib"

        if not path.exists():
            raise FileNotFoundError(
                f"Registre introuvable : {path}"
            )

        data = joblib.load(path)
        self.calibrators = data["calibrators"]

        return len(self.calibrators)

