from typesafe_sdk import Noul, TypeSafeClient, Noul


def is_this_a_recipe(recipe_name: str, recipe_description: str):

    state = f'''
        TITLE: {recipe_name}\n
        DESCRIPTIONS: {recipe_description}
    '''

    with TypeSafeClient(model='jev-latest') as client:
        response = client.system_one(state=state, questions={
            'is_this_a_recipe': Noul(instructions='Is this a title and description for a recipe?'),
            'is_this_enough': Noul(instructions='Is this a title and description enough to extract a recipe?')
        })

    print(f'Is this a recipe: {response.answers['is_this_a_recipe']}')
    print(f'Is this enough: {response.answers['is_this_enough']}')

    return
