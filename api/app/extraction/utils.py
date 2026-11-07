from typesafe_sdk import Noul, TypeSafeClient, Noul


def validate_metadata(title: str, description: str):

    state = f'''
        TITLE: {title}\n
        DESCRIPTION: {description}
    '''

    with TypeSafeClient(model='jev-latest') as client:
        response = client.system_one(state=state, questions={
            'is_this_a_recipe': Noul(instructions='Is this a title and description for a recipe?'),
            'is_this_enough': Noul(instructions='Is this a title and description enough to extract a recipe?')
        })

    return {
        'is_recipe': response.answers['is_this_a_recipe'],
        'is_complete': response.answers['is_this_enough']
    }
