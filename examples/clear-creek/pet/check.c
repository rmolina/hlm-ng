// Clear Creek PET regression test. Supply all seven AORC values before update.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "bmi_pet.h"

static void check(int status) {
    if (status != BMI_SUCCESS) {
        fprintf(stderr, "PET BMI call failed\n");
        exit(EXIT_FAILURE);
    }
}

static double step(Bmi *model, double u, double v) {
    const char *names[] = {
        "land_surface_radiation~incoming~longwave__energy_flux",
        "land_surface_air__pressure",
        "atmosphere_air_water~vapor__relative_saturation",
        "land_surface_radiation~incoming~shortwave__energy_flux",
        "land_surface_air__temperature",
        "land_surface_wind__x_component_of_velocity",
        "land_surface_wind__y_component_of_velocity"
    };
    double values[] = {330., 99000., .008, 600., 298.15, u, v};
    for (size_t i = 0; i < sizeof values / sizeof *values; ++i)
        check(model->set_value(model, names[i], &values[i]));
    check(model->update(model));
    double rate = NAN;
    check(model->get_value(model, "water_potential_evaporation_flux", &rate));
    if (!isfinite(rate) || rate < 0)
        exit(EXIT_FAILURE);
    return rate * 3600000.; // m/s to mm/h
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "Expected a PET configuration file\n");
        return EXIT_FAILURE;
    }
    Bmi model = {0};
    if (!register_bmi_pet(&model))
        return EXIT_FAILURE;
    check(model.initialize(&model, argv[1]));
    const double first = step(&model, 5., 2.);
    const double repeat = step(&model, 5., 2.);
    const double other = step(&model, 1., -1.);
    const double again = step(&model, 5., 2.);
    check(model.finalize(&model));
    printf("PET (mm/h)  %.9f  %.9f  %.9f  %.9f\n",
           first, repeat, other, again);
    // Check the absolute rate, repeatability, and response to changed wind.
    if (fabs(first - .5602431557) > 1e-9 || fabs(repeat - first) > 1e-9 ||
        fabs(again - first) > 1e-9 || fabs(other - repeat) < 1e-6) {
        fprintf(stderr, "Unexpected Penman-Monteith PET response\n");
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}
